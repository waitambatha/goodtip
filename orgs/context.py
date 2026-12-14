"""Where the user currently is: which organisation, and which group inside it.

Until this existed there was no answer to that question. The nav simply took
the first membership the query happened to return —

    primary = orgs[0] if orgs else None

— which is not a choice anyone made, is not stable between requests once
someone joins a second organisation, and cannot express "I am looking at
Marketing" at all. Everything about groups depends on being able to say where
you are, so it lives here rather than being re-derived per view.

TWO RULES WORTH KNOWING

1. The session records an id, never an object, and the id is re-checked on
   every read. A session outlives permission: someone removed from an
   organisation an hour ago still has its id in their cookie, and it must not
   be enough to keep showing it to them. This is the same reasoning as
   _parent_for() in views.py, where trusting an id that arrived from the
   client turned out to let anyone plant a department in any organisation.

2. A group is only ever current *within* its organisation. Switching
   organisation drops the group, because "Marketing" is not a thing that can
   survive a move to a different company.
"""
from .models import Group, GroupMember, OrgMember, Organisation

ORG_KEY = "current_org_id"
GROUP_KEY = "current_group_id"


# ONE PLACE PER PERSON, NOT PER DEVICE (14 Dec 2026).
#
# The choice used to live only in the session, and a session is one browser.
# Signing in on a phone started with no choice, fell back to the first
# organisation by name, and showed a different slate from the laptop: one
# fixture, and the Premier League offered as something to add. The account
# (User.context_org / context_group) is now the record; the session is a copy
# of it, refreshed at the start of every read. A picker on any device writes
# the account, so the other devices follow on their next page.
#
# An account that has never picked (null) leaves the session alone, which is
# also what keeps tests that plant a session id working.

def _sync_from_account(request) -> None:
    user = request.user
    acc_org = getattr(user, "context_org_id", None)
    if acc_org is None:
        return
    session = request.session
    if session.get(ORG_KEY) != acc_org:
        session[ORG_KEY] = acc_org
    acc_group = getattr(user, "context_group_id", None)
    if session.get(GROUP_KEY) != acc_group:
        if acc_group is None:
            session.pop(GROUP_KEY, None)
        else:
            session[GROUP_KEY] = acc_group


def _save_to_account(request, org_id, group_id) -> None:
    user = request.user
    if not getattr(user, "is_authenticated", False) or not hasattr(user, "context_org_id"):
        return
    if user.context_org_id == org_id and user.context_group_id == group_id:
        return
    from django.contrib.auth import get_user_model

    get_user_model().objects.filter(pk=user.pk).update(context_org_id=org_id, context_group_id=group_id)
    user.context_org_id = org_id
    user.context_group_id = group_id


def memberships_for(user):
    """Every organisation this user belongs to, ordered so a fallback is stable.

    Ordering by name rather than by insertion means the default context does
    not silently change when an unrelated membership row is written.
    """
    if not user.is_authenticated:
        return OrgMember.objects.none()
    return (
        OrgMember.objects.filter(user=user)
        .select_related("org")
        .order_by("org__name")
    )


def orgs_for(user) -> list:
    return [m.org for m in memberships_for(user)]


def current_org(request):
    """The organisation being looked at, or None.

    Falls back to the first membership when the session names one the user can
    no longer see, and writes the fallback back so the next request is cheap
    and so the stale id stops travelling around in the cookie.
    """
    user = request.user
    if not user.is_authenticated:
        return None

    orgs = orgs_for(user)
    if not orgs:
        _forget(request)
        return None

    _sync_from_account(request)
    chosen_id = request.session.get(ORG_KEY)
    if chosen_id is not None:
        for org in orgs:
            if org.pk == chosen_id:
                if getattr(user, "context_org_id", 1) is None:
                    # An account from before the record existed: this
                    # device's choice becomes everyone's.
                    _save_to_account(request, org.pk, request.session.get(GROUP_KEY))
                return org
        # Named an organisation they are not in any more.
        _forget(request)

    fallback = orgs[0]
    # Only write when it actually changes. Django's SessionBase.__setitem__
    # marks the session modified on every assignment, even a no-op one, and
    # this runs from the context processor on every authenticated page view —
    # so assigning unconditionally would mean a session write per page load
    # for the whole site.
    if request.session.get(ORG_KEY) != fallback.pk:
        request.session[ORG_KEY] = fallback.pk
    if getattr(user, "context_org_id", None) is not None:
        # The account named somewhere they have left: move the record too, or
        # the next request would copy the stale id back into the session.
        _save_to_account(request, fallback.pk, None)
    return fallback


def set_current_org(request, org) -> None:
    """Move to an organisation. Any current group is dropped with it."""
    request.session[ORG_KEY] = org.pk
    request.session.pop(GROUP_KEY, None)
    _save_to_account(request, org.pk, None)


def groups_for(user, org):
    """Approved groups inside `org` that this user has joined.

    Pending groups are excluded: a group someone proposed is not somewhere you
    can go until an admin says it exists.
    """
    if org is None or not user.is_authenticated:
        return Group.objects.none()
    return (
        Group.objects.filter(
            org=org,
            approval_status=Group.APPROVAL_APPROVED,
            memberships__user=user,
        )
        .select_related("kind")
        .distinct()
        .order_by("name")
    )


def current_group(request, org=None):
    """The group being looked at, or None for "the organisation itself".

    None is a real answer, not a missing one — it is the context in which tips
    belong to the organisation rather than to a group.

    THE FORGETTING IS SCOPED, AND THAT IS THE WHOLE SUBTLETY HERE.

    This answers two different questions depending on how it is called:

        current_group(request)            "which group am I standing in?"
        current_group(request, some_org)  "which group applies to some_org?"

    The self-heal below — drop the id when it no longer resolves — is right for
    the first and wrong for the second. dashboard_view asks the second, once per
    membership, to label each organisation's card. For a member of two
    organisations one of those calls is necessarily about the org they are NOT
    in, the id does not resolve there, and an unscoped pop threw away a
    perfectly good choice as a side effect of drawing a picker.

    What that cost: tips belong to a (user, org, group) triple, so the next
    confirm wrote group=None and the picks landed on the organisation's ladder
    instead of the group's — reported as "I selected tips, went to My Tips, and
    only found one". They were saved. They were in the other room. Whether it
    bit depended on the order memberships came back in, which is by org name,
    so it reproduced for one member and not the next and read as random.

    So the id is only forgotten when the question was about where the member
    actually stands. Asking about any other organisation is now a read.
    """
    user = request.user
    if not user.is_authenticated:
        return None

    asked_about = org
    org = org if org is not None else current_org(request)
    _sync_from_account(request)
    chosen_id = request.session.get(GROUP_KEY)
    if chosen_id is None:
        # The common case by far, and it must not touch the session: groups are
        # off for most organisations, and every page view runs this.
        return None

    def _forget_if_this_is_where_they_stand():
        """Only self-heal a choice that has genuinely gone stale.

        `asked_about is None` is the "where am I" call. Otherwise the pop is
        allowed only when the caller named the very organisation the session
        says the member is in — anything else is a question about somewhere
        they are not, and must not be able to move them.
        """
        if asked_about is None or asked_about.pk == request.session.get(ORG_KEY):
            request.session.pop(GROUP_KEY, None)
            if getattr(user, "context_group_id", None) is not None:
                _save_to_account(request, user.context_org_id, None)

    if org is None or not org.groups_enabled:
        # Groups switched off underneath someone standing in one.
        _forget_if_this_is_where_they_stand()
        return None

    group = (
        Group.objects.filter(
            pk=chosen_id,
            org=org,
            approval_status=Group.APPROVAL_APPROVED,
            memberships__user=user,
        )
        .select_related("kind", "org")
        .first()
    )
    if group is None:
        # Left the group, or it was declined, or it belongs to a different
        # organisation than the one now current.
        _forget_if_this_is_where_they_stand()
    return group


def set_current_group(request, group) -> None:
    """Step into a group. Its organisation becomes current too, so the two can
    never disagree about where the user is."""
    request.session[ORG_KEY] = group.org_id
    request.session[GROUP_KEY] = group.pk
    _save_to_account(request, group.org_id, group.pk)


def leave_group_context(request) -> None:
    """Step back out to the organisation, staying in it."""
    request.session.pop(GROUP_KEY, None)
    org_id = request.session.get(ORG_KEY)
    if org_id is not None:
        _save_to_account(request, org_id, None)


def is_group_member(user, group) -> bool:
    if not user.is_authenticated or group is None:
        return False
    return GroupMember.objects.filter(group=group, user=user).exists()


def tip_scope(request) -> dict:
    """The filter that says which tips belong to where the user is standing.

    Every tip query that should respect context goes through this, so "a tip
    belongs to the context it was made in" is stated once instead of being
    re-remembered — and forgetting `group` would not fail loudly, it would
    quietly pool a group's tips in with the organisation's.
    """
    org = current_org(request)
    return {"org": org, "group": current_group(request, org)}


def _forget(request) -> None:
    request.session.pop(ORG_KEY, None)
    request.session.pop(GROUP_KEY, None)
