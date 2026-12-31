# SPDX-License-Identifier: AGPL-3.0-or-later
"""The profile of a person: photo, name and links. It belongs to the account, not to a site."""

from collections.abc import Iterable
from typing import Any, cast

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from chapisho import social
from chapisho.addresses import list_url
from chapisho.blog import verified_accounts
from chapisho.forms import PhotoForm, ProfileForm, ProfileLinkForm
from chapisho.mastodon import verification_url
from chapisho.models import AuthorAddress, Domain, Post, ProfileLink, Site, User
from chapisho.photo import change_photo
from chapisho.studio import blog_url, save_moved, save_order


def credit_context(user: User, links: Iterable[ProfileLink]) -> dict[str, Any]:
    """The blogs that the person has to allow on Mastodon, which names them below links then."""

    handle = next((link.handle for link in links if link.handle), "")
    if not handle:
        return {}

    # Superadmins may write for a site without a role there.
    writes_for = Q(memberships__user=user) | Q(
        pk__in=Post.objects.filter(author=user).values("site")
    )
    # Blogs that name nobody do not name the person there either.
    sites = Site.objects.filter(writes_for, shows_authors=True)
    domains = (
        Domain.objects.filter(site__in=sites, is_primary=True)
        .select_related("site")
        .order_by("host")
    )
    server = handle.rpartition("@")[2]
    return {
        "handle": handle,
        "domains": [domain.host for domain in domains],
        "verification_url": verification_url(server),
        "own_pages": own_pages(user, handle, [domain.site for domain in domains]),
        "extra_fields_url": f"https://{server}/settings/profile",
    }


def own_pages(user: User, handle: str, sites: Iterable[Site]) -> list[str]:
    """The pages with a link back to the person's account, which Mastodon can verify."""

    paths = []
    for site in sites:
        # Mastodon does not know the password.
        posts = Post.objects.filter(site=site, author=user).public()
        if site.password or not user.name or not user.slug or not posts.exists():
            continue

        paths.append((site, list_url("author", 1, user.slug)))
        if social.account_url(handle) in verified_accounts(site):
            paths.append((site, list_url("home", 1)))
    return [url for site, path in paths if (url := blog_url(site, path))]


def profile_page(request: HttpRequest, **refused: forms.BaseForm) -> HttpResponse:
    """The page, with the `refused` form of a request instead of a fresh one."""

    user = cast(User, request.user)
    links = ProfileLink.objects.filter(user=user)
    context = {
        "photo_url": user.photo.url if user.photo else "",
        "photo_form": PhotoForm(),
        "about_form": ProfileForm(instance=user),
        "link_form": ProfileLinkForm(),
        "links": links,
        **credit_context(user, links),
    }
    response = render(request, "studio/profile.html", context | refused)
    # A refused form answers at its own address, and the page keeps its address and position.
    response["HX-Push-Url"] = reverse("profile")
    return response


@login_required
@transaction.atomic
def profile(request: HttpRequest) -> HttpResponse:
    if request.method != "POST":
        return profile_page(request)

    # A refused form changes its instance, and the page around it shows the account.
    user = User.objects.select_for_update().get(pk=request.user.pk)
    former = user.slug
    form = ProfileForm(request.POST, instance=user)
    if not form.is_valid():
        return profile_page(request, about_form=form)

    user.save(update_fields=["name", "slug", "bio"])
    AuthorAddress.objects.filter(user=user, slug=user.slug).delete()
    if former and former != user.slug:
        AuthorAddress.objects.create(user=user, slug=former)
    messages.success(request, _("Saved."))
    return redirect("profile")


@login_required
def photo(request: HttpRequest) -> HttpResponse:
    if request.method != "POST":
        return redirect("profile")

    form = PhotoForm(request.POST, request.FILES)
    if not form.is_valid():
        return profile_page(request, photo_form=form)

    change_photo(cast(User, request.user), form.cleaned_data["photo"])
    messages.success(request, _("Saved."))
    return redirect("profile")


@login_required
@require_POST
def remove_photo(request: HttpRequest) -> HttpResponse:
    change_photo(cast(User, request.user), None)
    messages.success(request, _("Deleted."))
    return redirect("profile")


def locked_links(request: HttpRequest) -> list[ProfileLink]:
    """The links in order, inside a transaction that other changes to them wait for."""

    user = User.objects.select_for_update().get(pk=request.user.pk)
    return list(ProfileLink.objects.filter(user=user))


@login_required
@transaction.atomic
def add_link(request: HttpRequest) -> HttpResponse:
    if request.method != "POST":
        return redirect("profile")

    form = ProfileLinkForm(request.POST)
    if not form.is_valid():
        return profile_page(request, link_form=form)

    form.instance.user_id = request.user.pk
    links = locked_links(request)
    save_order([*links, form.save()])
    return redirect("profile")


@login_required
@require_POST
@transaction.atomic
def move_link(request: HttpRequest, pk: int) -> HttpResponse:
    link = get_object_or_404(ProfileLink, user=request.user.pk, pk=pk)
    save_moved(locked_links(request), link, request.POST.get("direction"))
    return redirect("profile")


@login_required
@require_POST
def delete_link(request: HttpRequest, pk: int) -> HttpResponse:
    get_object_or_404(ProfileLink, user=request.user.pk, pk=pk).delete()
    return redirect("profile")
