# Scope

Chapisho is a self-hosted blog engine for people who would otherwise pick WordPress.
One installation serves several sites from one database.
Its writing interface takes Ghost's admin as the model.
Items marked *open* need a decision before their step starts.

## Sites

- A `Site` holds the domain, title, language, theme and settings.
- A middleware selects the site by the request's host. Unknown hosts get no site.
- Content, media, tags and memberships belong to exactly one site.
- A site can have further domains, which redirect to its main domain.
- Allowed hosts come from the database, so a new site needs no restart.
- An endpoint tells Caddy whether a domain belongs to a site, for certificates on demand.

## Studio

- The studio is Chapisho's own interface for writing and managing sites, built with Django views, htmx and Tailwind.
- It has a site switcher, posts, pages, the editor, media, tags, webmentions, team and settings.
- The site is part of the URL, and one place checks the rights of every studio view.
- The studio and the sign-in run on one domain, `SITE_URL`, for all sites, below `/studio/`.
- A blog may share that domain. The other blogs offer no studio.
- A session stays signed in while writing. Only sensitive actions ask for the passkey again.
- The strict Content Security Policy applies to every page.
- Superadmins manage all accounts and the background tasks in the studio. Django's admin has no page.
- Passkeys are bound to one host, so the other domains offer no sign-in.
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
- A contributor keeps writing during the review. An editor can return the post.
- A superadmin who creates a site becomes an admin in its team.
- Superadmins and site admins invite people. An invitation carries a site and a role.
- A site admin invites only to their own sites and sees only the accounts of these sites.
- Invitations also work for people who already have an account.
- An invitation to an address works only for the account with this address.
- A member who opens another invitation keeps their role.
- Nobody changes their own role or removes themselves.
- When a person loses the admin role of a site, their open invitations to it end.
- Removing a member keeps the account.
- Django's groups apply to all sites, so Chapisho does not use them.
- The studio shows only the sites of the account.
- An account has a profile: a photo, a name, one sentence and links to other places. All of it is optional.
- The profile belongs to the account and applies to every site.
- A site may show the author below each post and in the feeds. This is off at first.
- The blog never shows a username. It leaves out an author without a name.

## Content

- `Post` has a kind: article, note, photo or link. Notes and photos need no title.
- A link shares a page of another site. Its title leads there, and its text is the comment.
- A photo post with several images is a gallery. Images have an order, an alt text and a caption.
- `Page` is separate and appears in no feed or timeline.
- Posts and pages are drafts, in review, scheduled or published.
- Every published version is kept as long as its post or page. States from writing stay for 30 days.
- A version can be compared with the one before it and with the present state.
- A restored version changes the draft, its text and its details. Readers see it after the next update.
- Posts have tags. Permalinks stay stable; a changed slug redirects.
- A post has a random code of four characters, unique on its site, which never changes.
- Its address is the slug and the code, such as `/my-post-k3f9/`. Without a title, the code stands alone.
- The code alone finds the post. A page has an address without a code, such as `/about/`.
- Uploaded images get smaller variants and lose their location data.
- The address of an image cannot be guessed, but opens without a sign-in, also for a draft.
- Whoever writes may upload images and delete their own. Editors delete every image.
- An image in use cannot be deleted.

## Editor

- The editor is a visual one, built on [Lexical](https://lexical.dev) without React.
- It has blocks for images, galleries, videos, quotes, lists, code and dividers.
- Its interface is Chapisho's own, in every language of the studio.
- A post is stored as Lexical's JSON. Loading and saving it must not change it.
- Python renders the HTML from the JSON and admits only known blocks and safe links.
- Images are uploaded by drag and drop.
- Everything saves itself. Readers of a published post see changes only after an update.
- An older browser tab never overwrites a newer state.
- A video loads from its provider only after the reader clicks it.
- The server fetches its preview image and title once, while the author writes.
- Images and videos have three sizes: normal, wide and full width.
- Posts can form a series with an order of its own. A box in each post lists the published parts.
- Sites, tags and series have a description with bold and italic text, links and paragraphs.
- Editors and admins can add a block with HTML of their own, also with CSS and JavaScript. Its CSS holds for the block alone.

## Themes

- Each site picks its theme. Chapisho ships at least one.
- Site admins can upload themes as ZIP files, each for one site.
- Uploaded templates are untrusted code. They must reach neither settings nor other sites' data.
- Every theme therefore receives plain data, never model instances, from the first theme on.
- Code with a known language gets classes for colors, such as `code-keyword`. The theme sets the colors.
- Mermaid diagrams become an SVG on the server. A theme sets their colors with variables such as `--pele-fg`.
- A click on an image of a post shows it large, in every theme. A theme sets the look with variables such as `--lightbox-background`.
- A theme brings finished CSS or a `tailwind.css`, which the server compiles once, during the upload.
- A theme can ask for images of the site, such as a logo. The icon of the site belongs to every theme.
- A theme holds no JavaScript for the browser.
- Superadmins can admit themes with plugins of their own for Tailwind, which they alone upload. A plugin runs on the server.
- Templates are written in [Liquid](https://shopify.github.io/liquid/), with a budget of steps per page.
- A theme holds its texts as one JSON file per language. The language of the site applies.
- A site has one language. Translations of a post are out of scope.

## Connections

- Feeds exist per site, per kind and per tag.
- Webmentions are sent and received by background tasks.
- Received replies, likes and reposts appear below the post. A site admin or editor can hide them.
- Fetching a webmention's source must not reach private networks.
- The first mention from a host waits for an approval. Later ones from there appear at once.
- Hosts that many people share, such as brid.gy, are never trusted.
- A post may answer, like or share a page. Only the title of that page is stored.
- Every post needs content of its own: a text, an image or a video. A title or a reference alone is not enough.
- A schedule sends mentions every five minutes, so a planned post is announced too.
- Links that are removed and posts that are withdrawn are sent once more.
- The address of a withdrawn post answers with 410, so that other sites delete their mention.
- Deleting a mention removes all personal data in it. Pictures of its author are not stored.
- There is no comment form.
- A shared link shows the image chosen for the post, or else its first one, cropped.
- Its title and description come from the post. Authors may write other ones for shared links.
- Without an image, the link shows a drawn card with the title. An author may prefer the card anyway.
- Each post has its own pattern on the card, which stays the same when the title changes.
- Each site picks the style of its cards: lines, a gradient, shapes or a background of its own.
- Its colours are tuned palettes, so that the title stays readable.
- A person may upload a photo in the account. A site may show the one of the author on its cards.
- Deleting the photo deletes the cards that show it too.
- The picture of the site never stands for a post.
- *Open*: ActivityPub and Bluesky. The proposal is cross-posting first, native ActivityPub later.

## Delivery

- Finished pages of a blog stay in the cache for a minute. Every change that readers see drops them at once.
- A changed post drops its own page and the lists. The pages of other posts stay.
- Behind caddy-docker-proxy, Caddy serves the finished pages from files, without the app.
- The blogs stay online while the app is stopped, such as during an update.
- A planned post appears up to a minute after its time.
- A webmention drops the page of its post alone.
- Pages with a password are never kept.

## AI bots

- Each site ignores AI bots, blocks them, or supports them with Markdown. A new site ignores them.
- Blocking covers bots for training, search and assistants. Agents that act for a person stay allowed.
- Under Support, each post and page has a Markdown version, such as `/about.md`. AI bots get it at the address of the page too.
- `/llms.txt` lists the pages and the latest posts. Lists such as the start page stay HTML.
- A blocking site can admit assistants that fetch a page because somebody asked. This is off at first.
- Link previews and Applebot stay allowed too.
- Under Block, `robots.txt` names the bots, and every page answers them with a 403.
- The static server delivers images without this check. Their addresses cannot be guessed.
- Only the user agent tells what a bot is, so a bot under another name gets through.
- Drafts, scheduled posts and previews never reach a bot, whatever the choice is.

## Steps

1. Sites, roles and studio
2. Posts, pages, media and editor
3. Public pages, themes and feeds
4. Webmentions
5. Cross-posting to Mastodon and Bluesky
6. Uploaded themes
7. Import of someonewho.codes
