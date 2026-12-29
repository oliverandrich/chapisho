# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pages of the studio that connect a blog to an account on Mastodon."""

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.utils.crypto import constant_time_compare
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_POST
from django_htmx.http import HttpResponseClientRedirect

from chapisho.forms import MastodonForm
from chapisho.mastodon import SESSION_KEY, MastodonError, begin, complete, revoke
from chapisho.models import MastodonAccount
from chapisho.rights import Access, Right, site_view
from chapisho.studio import site_page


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

    context = {"account": account, "form": form}
    return site_page(request, access, "studio/mastodon_settings.html", context)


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
