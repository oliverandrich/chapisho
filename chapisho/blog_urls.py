# SPDX-License-Identifier: AGPL-3.0-or-later
"""The URLs of a site's own domains. HostMiddleware selects them; urls.py serves the studio."""

from django.urls import path

from chapisho import blog, feeds, markdown_pages, mentions, preview, site_icon
from chapisho.urls import static_urlpatterns

handler404 = blog.not_found

urlpatterns = [
    path("", markdown_pages.home, name="home"),
    path("page/<int:number>/", blog.home, name="home_page"),
    path("blog/", blog.latest, name="blog"),
    path("blog/page/<int:number>/", blog.latest, name="blog_page"),
    path("tag/<slug:slug>/", blog.tag, name="tag"),
    path("tag/<slug:slug>/page/<int:number>/", blog.tag, name="tag_page"),
    path("author/<slug:slug>/", blog.author, name="author"),
    path("author/<slug:slug>/page/<int:number>/", blog.author, name="author_page"),
    path("series/<slug:slug>/", blog.series, name="series"),
    *(
        route
        for form, ending in (("atom", "xml"), ("json", "json"))
        for route in (
            path(f"feed.{ending}", feeds.feed, {"form": form}, name=form),
            path(f"feed/<slug:kind>s.{ending}", feeds.feed, {"form": form}, name=f"kind_{form}"),
            path(f"tag/<slug:slug>/feed.{ending}", feeds.feed, {"form": form}, name=f"tag_{form}"),
            path(
                f"author/<slug:author>/feed.{ending}",
                feeds.feed,
                {"form": form},
                name=f"author_{form}",
            ),
        )
    ),
    path("sitemap.xml", blog.sitemap, name="sitemap"),
    path("webmention/", mentions.receive, name="webmention"),
    path("robots.txt", blog.robots, name="robots"),
    path("favicon.ico", site_icon.favicon, name="favicon"),
    path("archive/", blog.archive, name="archive"),
    path("archive/page/<int:number>/", blog.archive, name="archive_page"),
    path("search/", blog.search, name="search"),
    path("photos/", blog.photos, name="photos"),
    path("photos/page/<int:number>/", blog.photos, name="photos_page"),
    path("card/<str:key>.jpg", blog.site_card, name="site_card"),
    path("card/tag/<slug:slug>/<str:key>.jpg", blog.tag_card, name="tag_card"),
    path("card/series/<slug:slug>/<str:key>.jpg", blog.series_card, name="series_card"),
    path("card/author/<slug:slug>/<str:key>.jpg", blog.author_card, name="author_card"),
    path("card/entry/<slug:address>/<str:key>.jpg", blog.entry_card, name="entry_card"),
    path("preview/theme/<str:token>/", preview.theme_preview, name="theme_preview"),
    path("preview/<str:token>/", preview.preview, name="preview"),
    path("llms.txt", markdown_pages.overview, name="llms"),
    path("<slug:address>.md", markdown_pages.entry_markdown, name="entry_markdown"),
    path("<slug:address>/", markdown_pages.entry, name="entry"),
    *static_urlpatterns,
]
