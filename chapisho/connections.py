# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pages of the studio that connect a blog to an account on Mastodon."""

from typing import Any

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.crypto import constant_time_compare
from django.utils.text import slugify
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_POST, require_safe
from django_htmx.http import HttpResponseClientRedirect

from chapisho.addresses import entry_path
from chapisho.forms import DetailsForm, MastodonDefaultForm, MastodonForm
from chapisho.mastodon import (
    SESSION_KEY,
    MastodonError,
    allows_credit,
    begin,
    complete,
    revoke,
    verification_url,
)
from chapisho.models import MastodonAccount, MastodonStatus, Post
from chapisho.rights import Access, Right, site_view
from chapisho.status_text import MAX_CHARACTERS, compose, weight
from chapisho.studio import blog_url, site_page


@site_view(Right.CHANGE_SITE)
def mastodon_settings(request: HttpRequest, access: Access) -> HttpResponse:
    account = MastodonAccount.objects.filter(site=access.site).first()
    form = MastodonForm(request.POST if request.method == "POST" and not account else None)
    if form.is_valid():
        try:
            address = begin(request, access, form.cleaned_data["server"])
        except MastodonError:
            form.add_error("server", _("No Mastodon server answers at this address."))
        else:
            # The policy of the studio lets no form lead to another site.
            return HttpResponseClientRedirect(address)

    refused = MastodonStatus.objects.none()
    if account:
        refused = account.statuses().filter(problem=MastodonStatus.Problem.ACCESS)
    context = credit_context(account) | {
        "account": account,
        "form": form,
        "default_form": MastodonDefaultForm(instance=account),
        "is_refused": bool(account and account.is_refused) or refused.exists(),
    }
    return site_page(request, access, "studio/mastodon_settings.html", context)


@site_view(Right.CHANGE_SITE)
@require_safe
def bluesky_settings(request: HttpRequest, access: Access) -> HttpResponse:
    """Only an announcement so far."""

    return site_page(request, access, "studio/bluesky_settings.html", {})


def credit_context(account: MastodonAccount | None) -> dict[str, str]:
    """What studio/_mastodon_credit.html shows. Without a domain, there are no links to credit."""

    domain = account.site.primary_domain if account else None
    if account is None or domain is None:
        return {}
    return {
        "account": str(account),
        "domain": domain.host,
        "verification_url": verification_url(account.server),
    }


@site_view(Right.CHANGE_SITE)
@require_GET
def mastodon_credit(request: HttpRequest, access: Access) -> HttpResponse:
    """Asks the server, which the page itself does not wait for."""

    account = get_object_or_404(MastodonAccount, site=access.site)
    context: dict[str, Any] = credit_context(account)
    if not context:
        raise Http404
    context["is_allowed"] = allows_credit(account, context["domain"])
    return render(request, "studio/_mastodon_credit.html", context)


@site_view(Right.CHANGE_SITE)
@require_GET
def mastodon_callback(request: HttpRequest, access: Access) -> HttpResponse:
    """The server leads here after somebody allowed or refused the access."""

    begun = request.session.pop(SESSION_KEY, None)
    given = request.GET.get("state", "")
    if (
        begun is None
        or begun["site"] != access.site.pk
        or not constant_time_compare(given, begun["state"])
    ):
        messages.error(
            request, _("The connection was interrupted. Please connect the account again.")
        )
    elif not (code := request.GET.get("code")):
        messages.error(request, _("You did not allow the access."))
    else:
        try:
            complete(access, begun, code)
        except MastodonError:
            messages.error(
                request, _("The server did not complete the connection. Please try again.")
            )
        else:
            messages.success(request, _("The account is connected."))
    return redirect("mastodon_settings", site=access.site.slug)


@site_view(Right.CHANGE_SITE)
@require_POST
def disconnect_mastodon(request: HttpRequest, access: Access) -> HttpResponse:
    account = MastodonAccount.objects.filter(site=access.site).first()
    if account:
        account.delete()
        try:
            revoke(account)
        except MastodonError:
            text = _(
                "The account is disconnected here, but %(server)s did not confirm it. Please remove"
                " Chapisho there, in the settings of your account under the authorized apps."
            )
            messages.warning(request, text % {"server": account.server})
        else:
            messages.success(request, _("The account is disconnected."))
    return redirect("mastodon_settings", site=access.site.slug)


@site_view(Right.CHANGE_SITE)
@require_POST
def mastodon_default(request: HttpRequest, access: Access) -> HttpResponse:
    account = get_object_or_404(MastodonAccount, site=access.site)
    form = MastodonDefaultForm(request.POST, instance=account)
    if form.is_valid():
        # Only this, since another connection may replace the rest.
        account.save(update_fields=["shares_by_default"])
        messages.success(request, _("Saved."))
    return redirect("mastodon_settings", site=access.site.slug)


@site_view(Right.PUBLISH)
@require_GET
def mastodon_preview(request: HttpRequest, access: Access, pk: int) -> HttpResponse:
    """What Mastodon would show about the draft, for details that nobody saved."""

    post = get_object_or_404(access.posts().select_related("site"), pk=pk)
    if not access.may_publish(post):
        raise PermissionDenied
    get_object_or_404(MastodonAccount, site=access.site)

    # The field may hold anything while somebody types.
    slug = slugify(request.GET.get("slug", "")) or post.draft.slug
    reference = DetailsForm.base_fields["reference"]
    if "reference" in request.GET:
        try:
            address = reference.clean(request.GET["reference"])
        except ValidationError:
            address = ""
        post.draft.reference = address
    post.draft.reference_kind = request.GET.get("reference_kind", post.draft.reference_kind)
    status = compose(
        post,
        url=blog_url(access.site, entry_path(post, post.draft.address_with(slug))) or "",
        tags=request.GET.get("tags", "").split(","),
        own=request.GET.get("mastodon_text", ""),
        is_public=False,
    )
    context = {
        "status": status,
        "weight": weight(status.text),
        "limit": MAX_CHARACTERS,
        "hint": reference_hint(request, post) if status.answers else reference.help_text,
    }
    return render(request, "studio/_status_preview.html", context)


def reference_hint(request: HttpRequest, post: Post) -> str:
    """What happens on Mastodon with a post that answers a status there."""

    is_there = MastodonStatus.objects.filter(post=post).exclude(status_id="").exists()
    # Mastodon cannot make a reply of a status later, and never gets an unlisted post.
    if is_there or request.GET.get("visibility") == "unlisted":
        return ""
    if "shares_on_mastodon" in request.GET:
        return _("Appears on Mastodon as a reply to this post.")
    return _("Turn on “Share on Mastodon”, and your post appears there as a reply.")
