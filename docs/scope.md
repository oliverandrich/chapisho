# Scope

Chapisho is a self-hosted blog engine for people who would otherwise pick WordPress.
One installation serves several sites from one database.
Items marked *open* need a decision before their step starts.

## Sites

- A `Site` holds the domain, title, language, theme and settings.
- A middleware selects the site by the request's host. Unknown hosts get no site.
- Content, media, tags and memberships belong to exactly one site.
- A site can have further domains, which redirect to its main domain.
- Allowed hosts come from the database, so a new site needs no restart.
- An endpoint tells Caddy whether a domain belongs to a site, for certificates on demand.

## Admin domain

- The admin and the sign-in run on one domain, `SITE_URL`, for all sites.
- Passkeys are bound to one host, so the blogs' domains offer no sign-in.
- Drafts open on the blog's domain through a signed link that expires.

## Accounts and roles

A superadmin is a Django superuser. Every other right comes from a `Membership` of user, site and role.
One account can hold a different role on each site.

| Role        | Rights                                                             |
| ----------- | ------------------------------------------------------------------ |
| Superadmin  | Everything on every site, including creating and deleting sites    |
| Admin       | Everything on the site, except deleting it or changing its domains |
| Editor      | Writes, edits and publishes every post and page of the site        |
| Author      | Writes, edits and publishes their own posts                        |
| Contributor | Writes and edits their own drafts and submits them for review      |

- The roles follow WordPress.
- An editor or admin publishes a contributor's post. The contributor cannot edit it afterwards.
- Superadmins and site admins invite people. An invitation carries a site and a role.
- A site admin invites only to their own sites and sees only the accounts of these sites.
- django-ithibati sends no signal for an accepted invitation and needs one for this.
- Django's groups apply to all sites, so the admin does not offer them.
- The admin shows only the sites of the account and has a switcher between them.

## Content

- `Post` has a kind: article, note or photo. Notes and photos need no title.
- A photo post with several images is a gallery. Images have an order, an alt text and a caption.
- `Page` is separate and appears in no feed or timeline.
- Posts and pages are drafts, in review, scheduled or published.
- Posts have tags. Permalinks stay stable; a changed slug redirects.
- Uploaded images get smaller variants and lose their location data.

## Editor

- Texts are written in Markdown, inside the Unfold admin.
- The editor has a toolbar, a live preview and image upload by drag and drop.
- The rendered HTML is sanitized and stored next to the Markdown.

## Themes

- Each site picks its theme. Chapisho ships at least one.
- Site admins can upload themes in a later step.
- Uploaded templates are untrusted code. They must reach neither settings nor other sites' data.
- Every theme therefore receives plain data, never model instances, from the first theme on.
- Themes bring compiled CSS. A server needs no Tailwind run for an uploaded theme.
- *Open*: a restricted Django template engine or a sandboxed language. A spike decides before the first theme.

## Connections

- Feeds exist per site, per kind and per tag.
- Webmentions are sent and received by background tasks.
- Received replies, likes and reposts appear below the post. A site admin or editor can hide them.
- Fetching a webmention's source must not reach private networks.
- There is no comment form.
- *Open*: ActivityPub and Bluesky. The proposal is cross-posting first, native ActivityPub later.

## Steps

1. Sites, roles and admin
2. Posts, pages, media and editor
3. Public pages, themes and feeds
4. Webmentions
5. Cross-posting to Mastodon and Bluesky
6. Uploaded themes
7. Import of someonewho.codes
