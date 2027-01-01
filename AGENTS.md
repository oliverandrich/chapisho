# AGENTS.md

Conventions for this Django project. They apply to people and coding agents alike.

## Layout

The project uses the [single folder layout](https://noumenal.es/notes/django/single-folder-layout/).
Models, views, templates and commands live in the project package next to `settings.py`.
The project package is the directory named after the project.
It is itself the one Django app in `INSTALLED_APPS`.
`<package>.User`, a subclass of `AbstractUser`, is `AUTH_USER_MODEL`; account fields go there.
`profile.py` serves the profile of an account at `/studio/profile/`: `photo`, `name`, `slug`, `bio` and the `ProfileLink` rows.
`_picture_input.html` shows its photo and the icon of a site.
`DropAreaInput` lies unseen over a picture in an element with `data-drop-area`, so the browser takes a click and a dropped file.
`assets/js/drop_area.mjs` only marks that area and refuses a file beside it. The page for preview images uses both too.
A form that saves itself has `hx-trigger="change, submit"` and `hx-sync="this:drop"`, which drops a second request until the answer is there.
With several choices, such as a select, it has `hx-sync="this:queue last"` instead, so the last choice is saved.
The waiting request belongs to the element, so such a form keeps it through `hx-swap="outerMorph"`.
`hx-disable` would take the focus from the field.
A form has a button if somebody types in it or tries something out first, such as the card settings.
`_add_form.html` is a form for a new row of a list, behind a link with a plus icon. `assets/js/add_form.mjs` opens and closes it.
The studio shows people by `User.display_name`, with `_person.html` or `_avatar.html`.
Never show `username` on a blog: it is the login, and accounts named by address have none.
An email address belongs to one account at most, whatever its case.

Do not create apps by default.
Run `mise run manage startapp <name>` only when a part needs its own models and boundary.
A reusable app or a clearly separate domain justifies one. File size alone does not.

- `<package>/`: settings, URLs, views, models, templates, locale, management commands
- `tests/`: the test suite
- `assets/`: static source files; `assets/css/tailwind.css` is generated
- `docker/`: Dockerfile and entrypoint for production
- `logs/`: log files of management commands, ignored by git

## Sites and hosts

One installation serves the studio and any number of blogs.
`<package>/middleware.py` selects between them by the request's host, and by the path on the host of `SITE_URL`.
That host serves the studio below `/studio/`, with `<package>/urls.py`. A new route of the studio belongs into `studio_urlpatterns` there, and one about a site into `site_urlpatterns`.
`entry_urlpatterns()` holds those that posts and pages share, such as `edit_post` and `edit_page`.
A site may have the same host as its domain, and its blog serves all other paths then. Without one, `/` leads to the studio.
A link from the studio to a blog needs `target="_blank"` or `hx-boost="false"`, or htmx puts the blog into the page.
A site's primary domain serves its blog, with `<package>/blog_urls.py`, and `request.current_site` names the site.
A site's other domains redirect to the primary one with a 308.
Every other host gets a 404.
`ALLOWED_HOSTS` admits any host, because this middleware checks it against the database.
Only `HealthMiddleware` may precede it.
`<package>/page_cache.py` keeps finished pages, feeds and Markdown in the default cache for `PAGE_CACHE_SECONDS`, 60 by default.
In `DEBUG` and in the tests it is off. `tests/test_page_cache.py` turns it on.
A saved or deleted post drops its own page and all lists, through `Site.lists_version`. Everything else drops the site, through `Site.pages_version`.
An entry without `updated_at` was never published and drops nothing, nor does a new image, tag or series.
`renew_image()` drops the posts that show an image, or the site if a page, its theme or its preview images do.
Signals do both. `update()` and `bulk_update()` send none, so call `renew_entries()` or `renew_pages()` after them.
A theme must therefore show nothing about other posts on the page of a post. The box of a series is the exception, which `content.py` renders.
`<package>/page_files.py` writes the same pages as files below `PAGES_ROOT`, which Caddy serves. Without that setting it does nothing.
Only the worker writes them, after each change and once a minute. It compares `wanted_pages()` with the manifest of the present version.
One worker builds a blog. Others leave it alone, and the first one looks for changes after its build.
Each minute, every outdated blog becomes a task of its own, with a low priority, so other tasks run in between.
A key there changes with everything that its page shows. A new list or feed belongs into `list_paths()`, and its address into the labels of `docker/compose-complete.yaml`.
A build links unchanged pages to the former version. Then the symlink with the name of the host leads to the new folder.
`release()` in `page_cache.py` is part of each key: a hash of the code, the templates and the installed packages.
`draw_cards()` then adds the images for shared links, some seconds at a time, so the pages do not wait for them.
`withdraw()` deletes at once what nobody may see any more, such as a post in the trash.
A file has no headers of its own. `with_policy()` puts the policy of the page inside, and the labels send the other headers.
The labels name the AI bots. After an update of django-bots, `tests/test_page_files.py` prints the new lines.
Bots of a blog that blocks them get no file. Caddy asks Django then, which decides.
A new model that a blog shows belongs to the signals in `apps.py`. A field that readers never see belongs to `UNSEEN`.
Change a mention inside `dropping_pages()`, which drops the page of its post alone.
What the worker collects from Mastodon uses `dropping_entries()` with `at_once=False`, so the files follow within a minute.
A replaced avatar is the exception, since its old file is deleted at once.
A page that must not be kept needs a `Cache-Control` header of its own, such as from `never_cache`.
A page of a blog must not depend on the query, the language of the browser or a cookie, since the key names none of them.
Browsers get `no-cache` and an `ETag`, so they ask each time and receive a 304 response.
`HostField` in `<package>/hosts.py` stores and looks up host names in Punycode and lower case.
In development, Chrome opens names such as `blog.localhost` without an entry in `/etc/hosts`.

`<package>/rights.py` holds the rights of each role.
Every studio view about a site uses `@site_view(Right.X)` and receives an `Access`.
It answers through `site_page()`, which passes the `Access` to the template.
`studio/base.html` builds its navigation with `{% studio_frame %}` from `<package>/templatetags/studio.py`.
Add a page to `navigation()` there, with the right it requires. A settings page belongs below Blog, Design, Access or Networks.
ithibati's account pages extend `studio/account.html` and show the site used last.
Forms render each field with `studio/_field.html`.
`Site.objects.all().visible_to(user)` returns the sites of an account.
`Post` and `Page` share the abstract model `Entry`.
It holds what readers see. `entry.draft`, a `PostDraft` or `PageDraft`, holds the text and the details that somebody works on.
Both inherit the shared fields from `Text`, and those of posts from `PostDetails`, so `entry` and `entry.draft` fit the same functions.
Only `publish()` brings the draft to the readers, all of it at once. `reset_draft()` goes the other way.
`COPIED` lists the fields that both copy and that `has_changes` compares. A new detail belongs there.
A draft has existing tags and an existing series as relations, and new ones by name in `new_tags` and `new_series`. `publish()` creates them.
The secret of an unlisted post belongs to the post alone, since the address of a link must stay.
`Entry.save()` creates the draft of a new entry.
A list of the studio needs `with_drafts()`, or each row sends a query of its own. A page of the blog must never read a draft.
`tests/test_drafts.py` gives both different texts and looks at every page. Tests create entries with `make_entry()` from `tests/entries.py`.
`<package>/content.py` turns the editor's JSON into HTML and raises `ContentError` for anything else.
A new kind of block needs a method there and a node in `assets/js/editor/blocks.mjs`.
It accepts the nestings that Lexical creates from pasted pages, since a refused state cannot be saved.
`assets/js/editor/containers.mjs` holds the rules of the blocks with other blocks inside: the box beside the text, and quotes.
They keep paragraphs and lists, a box also headings of one size, and other blocks move below. Lexical's `getTopLevelElement()` returns a line inside, not the box or the quote.
A quote is a `quote-container` once somebody changed its post, and a `quote` before.
Its last line may be a `quote-source`, which `content.py` renders as the `<figcaption>` of a `<figure class="quote">` around the `<blockquote>`.
A theme gets the classes `left` and `right`, for an info box and for the box of a series. In a grid `float` has no effect, so the blocks of a text stand in none.
`<package>/writing.py` holds the lists of posts and pages, the editor's page and its autosave.
`<package>/overview.py` holds the first page of a site. It shows the same rows through `entry_rows()` and `mention_rows()`.
`<package>/lists.py` reads the search and the filters of a list from its address.
`<package>/search.py` searches posts and pages. `search_index.py` holds what the database stores for it.
`Entry.search_vector` finds the forms of a word, by the rules of `Site.language`. `Entry.search_text` finds parts of words, through `pg_trgm`.
`Entry.save()` writes both. A field of a post that the search reads besides belongs into `SEARCHED_TOO`, so never change one with `update()`.
The draft has both too, for the studio. Those of the entry hold what readers see, without the caption of a cover.
The task `renew_search` follows a change of the language.
`search()` in `blog.py` serves `/search/` with the template `search`. No cache and no file keeps it, and one address has `SEARCHES_PER_HOUR`.
A theme gets the `hits`, each with a `passage` as HTML. `Theme.render()` takes the template of the default theme if a theme has none.
All other lists search short texts with `containing_words()`.
A save names the `revision` it started from; any other revision answers 409 and stores nothing.
`assets/js/editor/autolink.mjs` links an address once, when somebody completes or pastes it.
`assets/js/editor/save.mjs` repeats a state unchanged until it gets an answer.
`<package>/details.py` stores the details of the panel. They save themselves with the text, in one request and with one `revision`.
`save.mjs` sends them only after a change, and `store_changed()` takes each valid field. A refused one keeps its stored value, and `page.mjs` shows the reason below it.
The answer brings what a change of the page needs, such as the badges, the box of the series and the end of the address, since nothing loads the page anew.
A script that changes a field of the panel must dispatch `change`. A password waits until somebody leaves its field, and only its hash is stored.
The draft keeps it while somebody tries another visibility. Publishing a public post drops it.
`<package>/publishing.py` holds the buttons of the details panel: submit, return, publish, trash.
Its form names the `revision` of the draft, which each change of the text or the details raises. An outdated tab therefore changes nothing.
`check()` there refuses a draft that is not ready. `Entry.publish()` refuses a taken address.
The panel is a popover of the type `manual`, so it stays open beside the text. `.editor-page` in `editor.css` moves the text only as far as the panel would cover it.
Below 72rem, the panel lies above the text. `page.mjs` and `panel.js` use the same width.
`panel.js` opens it again after a form or a reload, before the browser shows the page.
`change_entries()` there moves the selected entries of a list into the trash, restores them or deletes them.
`Entry.objects` leaves out the trash, and `Entry.everything` includes it. A relation such as `mention.post` includes it too.
A restored entry is as it was, but a page gets a new address if another one took its own.
Images of an entry in the trash count as used. After 30 days there, the task `empty_trash` deletes the entry.
`<package>/versions.py` keeps earlier states of posts and pages through django-reversion.
Only `record()` there stores one: after a publication, and before a change overwrites a state, at most every five minutes.
`EntryVersion` adds the reason, the names of the tags and the time of recording to reversion's `Revision`.
The task `prune_versions` deletes versions from writing after 30 days. Published ones stay as long as their entry.
Never call reversion's `revert()`: it would reset the status, the address and the `revision` that a save checks.
A new field of `Entry` that a person changes belongs into `STATE` or `POST_STATE` there, and into `comparison.py`.
`ImageUse` holds which entry shows which image: in the draft, for readers, or in a published version.
`Entry.save()` keeps its rows, and `versions.record()` adds those of a version. An image without a row can be deleted.
Never change `content`, `cover` or `card_image` with `update()`, neither of an entry nor of a draft. A new block with images belongs into `content.image_ids()`.
The images of versions from writing get no row, so they may be deleted.
`<package>/history.py` shows the versions of an entry. It deletes single ones from writing, but no published one.
With `?compare=before` or `?compare=present` it shows differences instead, through `<package>/comparison.py`.
`<package>/diff.py` compares the rendered blocks, so a rewrite of the editor's JSON alone is no difference.
Words are compared in text blocks only. Images, code and embeds count as added or removed.
`versions.restore()` puts the text and the details of a version into the draft. The address, the date and the visibility stay.
`versions.discard()` puts what readers see into the draft. Both first record the present draft, whatever the interval.
The utility `entry-text` in `app.css` styles the HTML of `content.py` in the studio.
`<package>/preview.py` shows the draft on the blog's domain, through a signed link that expires after a week.
`<package>/blog.py` serves the timeline, posts and pages, and `<package>/theme.py` renders them.
`<package>/addresses.py` builds the addresses of a blog and finds what stands there. `<package>/theme_data.py` holds what a theme gets.
A theme is a folder such as `<package>/themes/default`, with `templates`, `locales` and `assets`.
Its templates are Liquid, since a theme may come from anybody. They get plain values, never a model.
`site_data()` and `entry_data()` in `theme_data.py` list everything a theme gets.
`archive_data()` does so for the archive and for a series. `name_of_post()` names a post without a title: a photo by its caption, its words or the description of its first image.
The filter `date` knows the forms `long`, `short`, `day` without the year, and `iso`.
`photos()` in `blog.py` shows the images of all public posts at `/photos/`, each one once, with a link to the newest post that shows it.
`photos_of()` finds them through the `position` in `ImageUse`, so covers and the images that belong to a link stay out.
`Site.shows_covers` turns cover images on. `Entry.shown_content` puts the cover before the text.
Feeds, Markdown and `sharing.py` read that property, while a theme gets `entry.cover` apart.
The settings of a site hold its description, its icon and its `Link`s in the menu and the footer.
A link to a page appears on the blog only while readers can open the page.
`TargetField.LISTS` in `forms.py` holds the lists that a link can lead to, by the name of their route. Its `is_current` tells a theme that it leads to the present page.
`site_icon.py` turns an uploaded image into `Site.icon`, a square PNG of up to 512 pixels that is none of the media.
Beside it lie copies with 192, 180 and 64 pixels. `Site.icon_image()` finds one, and never enlarges the icon.
`Site.icon_side` is empty for an icon from before these copies, whose single file serves all sizes.
`head()` in `blog.py` names it as the icon of each page, so a theme needs nothing for that. A theme may show it as `site.icon`, with `src`, `width` and `height`.
The default theme is a design of its own. The license of Tailwind Plus forbids themes made from its templates.
Its styles are Tailwind CSS. `tailwind.css` beside its `theme.json` holds the colors and the rules with `@apply` for the HTML of `content.py`. The templates hold the classes of everything else.
`mise run runserver` and `manage.py tailwind build` compile it to `assets/tailwind.css`, through `TAILWIND_CLI_CSS_MAP`. Git ignores the result.
Prefer the scale and the palette of Tailwind to values of one's own. The colors use `light-dark()`, so no class needs the variant `dark`.
A frame of an HTML block loads this CSS without any template, so the styles of `html` and `body` belong there.
Below `.custom-html` it gives the elements the margins and sizes of the browser back, which Tailwind's preflight removes.
Its download is the start for themes of other people, so its source must pass `check()` in `theme_styles.py`. The theme `plain` shows the way without Tailwind.
Its font, Mulish, lies in its assets. A blog loads no font from another server, which would learn about the readers.
Its layout shows `content_for_head`, where `head()` in `blog.py` adds what Chapisho needs, such as `assets/js/embeds.mjs`.
That script puts the player in place of the preview image after a click, and keeps the title below it. Nothing loads from the provider before.
Only YouTube, PeerTube and the posts below have a treatment of their own. Everything else is a frame, an embed with the platform `frame`.
`Site.frames_wait` decides whether a frame waits below an overlay with a button, or loads at once near the viewport.
`FRAME_LINKS` in `embeds.py` turns links to Vimeo, TikTok and Instagram into frames. A new site needs an entry there, and its name among the words of the slash menu in `editor.mjs`.
Vimeo tells the title of a video. The frames of TikTok and Instagram get the name of the site.
`assets/js/frames.mjs` builds these frames and reads the reported heights, for the blog and the editor.
The editor shows the frame itself, whatever `Site.frames_wait` says. It takes clicks only while its block is selected.
`assets/js/editor/measure.mjs` measures a frame in the width of its block and of a phone, so its overlay has the right size.
It does so for a new frame, after a change of the width and with "Load again". For the full width it assumes 1280 pixels.
Every block with content of another site has "Load again" in its bar. What fails to load leaves the old content in place.
Images, videos, frames and diagrams can be wide. The cards of posts and links are text and keep its width.
`allow_frames()` in `policy.py` therefore lets the page of the editor load frames from any site.
`assets/js/editor/embed_code.mjs` reads the embed code of a site in the browser. Its HTML and scripts are never stored.
A code of a known video or post becomes the block of its link. Any other iframe becomes a frame.
It stands without a border, and a `<figcaption>` names its title and its site.
It keeps an https address, its heights and a title that somebody can write.
`embeds.py` reads the page at the link of an embed. A page without a video becomes a bookmark.
A PeerTube server names itself in `og:platform`. The editor stores that as the `platform` of the node, since any site may have such an address.
`with_sources()` in `blog.py` adds the PeerTube and Mastodon servers and the frames of a page to its `frame-src`.
`social_posts.py` reads a post on Mastodon, Bluesky or X. The node `social-post` stores its words as text with links, never HTML of the other site.
Its avatar, up to four images and the image of a recommended page become images of the site, with the descriptions of the post.
The card is a copy. "Load again" in the editor replaces it, and a deleted post keeps its words. "Remove images" takes the images out.
A video shows its preview image, and a click loads the original. X names no images without a paid account.
A post that not everybody may read, and one without words and images, becomes a bookmark. Bluesky's oEmbed refuses posts for signed-in people.
Pixelfed, Friendica and Misskey offer no public API like Mastodon's, so their posts become bookmarks.
A button of `embeds.mjs` loads the original in a frame. Each site reports the height of its frame in a message of its own form.
A date in the text needs `localized()` from `theme_data.py` around `content.render()`, since the browser of a reader chooses the language otherwise.
`bookmarks.py` reads a page of another site for a card. Its image never stands for the own post.
Only a page shows the card. `content.render()` without `on_page` writes its words, for feeds and for Markdown.
`sharing.py` chooses the image that other sites show with a link, and `cards.py` crops or draws it.
Tags, series and authors have a card with their name, at an address of its own. All other lists show that of the site.
Its `thumbnails()` chooses the images in the studio's lists, where a drawn card never shows.
`assets/js/editor/card.mjs` shows the same image and texts in the details panel, for the draft.
`share_title` and `share_description` replace the texts of a shared link, never those on the page.
Its address contains a hash of everything visible. After a change of the drawing, raise `cards.VERSION`.
White or black words must stay readable on every palette, which `tests/test_cards.py` measures.
`diagrams.py` turns Mermaid's text into an SVG on the server. The content stores the text alone.
Pele, vendored in `chapisho/vendor/pele`, draws it in QuickJS; `mise run update-pele <version>` replaces it.
`safe()` there admits known elements and attributes only. A new release of Pele may need more of them.
`assets/css/diagrams.css` holds its styles, and a theme sets the variables `--pele-*`.
Feeds and the Markdown version get the text as code. Excerpts leave diagrams out.
The editor sends the text to `draw_diagram()` in `writing.py` and shows the same SVG. No browser loads Pele.
`custom_html.py` holds the block for HTML of one's own, the node `html`, also with `<style>` and `<script>` elements. nh3 closes its elements and removes handlers.
`for_page()` there keeps the code, for the page and the preview alone. `clean()` removes it, for feeds, Markdown and the search.
Its CSS moves to the start of the block and holds for the block alone, through `@scope`. `with_sources()` in `blog.py` adds the hash of that CSS to the policy of the page.
A block with a script stands in a frame without an origin, as a `srcdoc` with a sandbox. The script reaches neither the page, nor cookies, nor the studio.
Never add `allow-same-origin` to `SANDBOX` there. A blog may share its host with the studio, and a script would act for whoever is signed in.
The frame follows the policy of its page, which admits its scripts and its CSS by their hashes. Nothing loads from other servers.
`with_stylesheets()` in `blog.py` gives the frame the stylesheets of the finished page, so a theme needs nothing for it.
`html_block.html` puts the elements of a page around the block, and `assets/css/html_block.css` takes their margins and backgrounds away.
`assets/js/html_block.js` reports the height from the frame, and `html_blocks.mjs` applies it on the page.
Only accounts with `Right.WRITE_CODE` add or change such code; `save()` in `writing.py` compares it. A signature lets an author undo a cut.
Never put this HTML into a page of the studio, since htmx would follow its attributes. `content.render()` with `in_studio` shows the code.
The editor shows the result in a frame with the same document, `code_frame()` in `writing.py`. `assets/js/code_frame.js` runs there.
The editor measures the height of a block with a script after a change and after "Run JavaScript", and the page keeps that place free.
In Firefox, Playwright reads a frame as if somebody had clicked there, and a click may lead the page away. Tests of the sandbox let the page tell the result.
The script runs there only after a click, since an endless loop could block the editor. A change loads the frame anew.
Its `images` name the images of the media page in the HTML, so that they count as used.
`highlighting.py` marks the parts of code with classes such as `code-keyword`, which a theme colors. Feeds get plain code.
`assets/js/editor/language.mjs` offers the same languages in the editor.
`highlight.mjs` there asks `highlight_code()` in `writing.py` for the parts, and colors them with the CSS Custom Highlight API.
The text of the editor stays unchanged. `app.css` holds the colors, which are those of the default theme.
A language is new to `LANGUAGES` there only if `tests/test_highlighting.py` finds its lexer fast for hostile texts.
`STATICFILES_DIRS` serves the assets, and the filter `asset_url` builds their address.
`mentions.py` receives webmentions, and its task checks them. It refuses the hosts of `BlockedHost` and all below them. `microformats.py` reads the foreign page.
That task has the lowest priority of all, since strangers decide how many there are.
`announcing.py` sends webmentions. Its schedule compares what readers see with `SentMention`.
Requests to addresses from strangers go through `outbound.request()`, which refuses private networks.
`mastodon.py` connects a blog to its `MastodonAccount`, with OAuth and PKCE. Its requests go through `outbound.request()` too, and a token follows no redirect.
`connections.py` holds the pages of the studio for it.
Each connection registers an app of its own, since servers delete unused ones. The session holds the state until the server leads back.
`HttpResponseClientRedirect` leads there, since `form-action` lets no form lead to another site.
`crossposting.py` shares public posts there, never unlisted ones, pages or those of a blog with a password.
`Post.shares_on_mastodon` is empty until somebody publishes the post or changes the choice. Posts without a choice are never shared.
`plan()` there runs after each change in the details panel. The task `share_posts` finds planned posts and repetitions each minute.
A `MastodonStatus` holds what the server got. It outlives its post, so that the worker can delete the status too.
A post that becomes a draft, unlisted or planned again loses its status. One in the trash keeps it.
Its `key` keeps a repeated request from creating a second status. Mastodon knows it for an hour, GoToSocial ignores it.
`adopt()` therefore looks for the status on the server before each repetition, by its source text.
The status of a note or a link names the blog only if the blog holds more than the status.
Every text follows the limits of Mastodon, also on a server that admits more.
`reactions.py` collects replies, favourites and boosts as rows of `Mention` with a `person`. Only Mastodon itself counts, no other software.
`collect_reactions` reads the notifications of each account every five minutes, and looks at each status itself by the age of its post.
A new reply brings the post back to the frequent looks, since the account hears nothing of its own answers from another client.
Replies wait for an approval, which holds for the person alone. An answer of the blog's account approves the reply above it, once. A `BlockedHost` with an "@" in front is a person.
`Mention.source` holds numbers of the server only. `discard()` empties the row and keeps it, or the next look would bring the reply back.
Change a mention that readers see inside `dropping_entries()`, if its row may be new.
`mention_data()` in `theme_data.py` gives a theme the replies in the order of the conversation, each with its `depth` and the name of whom it answers in `to`.
`mentions.networks` holds the name of each network, the address of the post there and the numbers of `likes` and `reposts`. Readers see no names of these people.
`Mention.origin` tells where a reaction comes from. A theme gets it as `on` in each reply, the name of the network or the host of a webmention.
A change of a `MastodonStatus` that adds or removes its address needs `dropping_entries()`, since the page links to it.
`answering.py` sends an answer from the studio at once, without the worker, and stores it as the status that the server returns.
The key of the request consists of the form and its text, so a repetition creates no second answer and a changed text no lost one.
Deleting a reply of the blog itself deletes it on Mastodon first. If that fails, the reply stays in both places.
`avatars.py` keeps a square copy of the picture of each person with a reply, as an `Avatar`. It goes within minutes after the last reply.
`status_text.py` composes the text, for the server and for the preview in the details panel.
Tests of it never reach a real server: `Server` in `tests/test_crossposting.py` stands for one.
`encryption.py` encrypts secrets that the app needs again, with a key from `SECRET_KEY`. After a change of it, `SECRET_KEY_FALLBACKS` or a new connection helps.
Foreign HTML may be built to take long to parse. `microformats.py` stays linear, which mf2py, Beautiful Soup and html5lib do not.
In a theme, no argument of `render` may have the name of the rendered file, since Liquid drops it.
`entry.author` holds the person of a post: `name`, `url`, `bio`, `photo`, `links` and `handle`, or nothing. `url` is empty without a page. `Site.shows_authors` turns it on.
`author_of()` in `theme_data.py` decides whom the blog names, for themes and feeds alike.
`/author/<slug>/` shows a person and their posts on this blog, with the template `timeline` and `author` in its data. `find_author()` in `addresses.py` decides who has such a page.
`linked_accounts()` adds a link with `rel="me"` to its head, so Mastodon can verify it. The start page gets those of all authors in the team, through `verified_accounts()`, while `Site.verifies_authors` is on.
`User.slug` is the address of that page, the same on each blog, made from the name and never from the username. `AuthorAddress` keeps the former ones, which redirect.
`sharing_tags()` names an account on Mastodon in `fediverse:creator`: that of the author, from the links in their profile, or else that of the blog.
Mastodon shows it only if the account allows the domain. `allows_credit()` in `mastodon.py` asks the server for it.
`site.social` holds the links to profiles with an `icon` and `is_profile`, for `rel="me"`. `social.py` names the services and finds the one of an address.
Its logos, vendored in `<package>/vendor/simple_icons`, come from `mise run update-simple-icons <version>`. Check the license of a new one.
A theme marks its pages up with [microformats2](https://microformats.org/wiki/microformats2), which other sites read after a webmention.
`Site.theme` names the folder. `render()` in `blog.py` shows the default theme if another one fails, and keeps the error for the studio.
`locales/<language>.json` holds the texts of the theme for the filter `t`; English is the fallback.
`theme_name` and `theme_description` there describe the theme in the studio.
`theme.json` declares the settings of a theme, with a `key`, a `type` and a `default` each. `locales` hold their names, as `setting_<key>`, `setting_<key>_<choice>` and `setting_<key>_hint`.
A setting is worth it only if two blogs with the same theme want it different. The layout, such as excerpts or whole texts in lists, belongs to the theme.
`Site.theme_settings` stores the values by the name of the theme. `Theme.values()` falls back to the default for each one that does not fit.
A color that somebody changed reaches the CSS as `--setting-<key>`, with a readable tone as `--setting-<key>-light` and `--setting-<key>-dark`, which the browser computes. The theme gives its default as the fallback of `var()`.
A setting of the type `image` has no default. It holds the number of an `Image`, which `theme_images()` in `theme_data.py` turns into its data for the template, or into nothing.
Each image has a form of its own in the studio and stays when the other settings go back to their defaults. The media page counts it as used, also for a theme that is not shown.
Templates get them as `settings.<key>`, but a file of `render` only if it is passed on. The form on the page "Look" is a `ThemeForm`.
`site_themes.py` finds the themes of a site: those of Chapisho and each `UploadedTheme`, which belongs to one site. Code that shows a blog loads a theme there, not with `theme.load()`.
A version of an uploaded theme is a folder below `THEMES_ROOT`, named by a hash of its content. `/theme/<version>/<file>` serves its assets, and the labels in `docker/compose-complete.yaml` do so with the same headers.
The templates beside them stay private. `UploadedTheme.waiting` names a new version of the theme in use, until somebody takes it over.
The task `prune_themes` deletes versions that no site has any more, after three days, since pages and browsers still name them.
`theme_uploads.py` checks a ZIP file and renders every kind of page before a site can use the theme. A theme holds no JavaScript.
The policy of a blog admits the scripts in `SCRIPTS` of `blog.py` alone. With all scripts of the host, a theme could load htmx and send requests to a studio there. A new script of the blogs belongs into that list.
Data that a theme gets for the first time belongs into `sample_pages()` there too. `tests/test_theme_uploads.py` compares it with real pages. A new template belongs into `PAGES`.
`docs/themes` explains this data, the templates, the tags and the filters. `tests/test_theme_docs.py` names what is missing there.
`theme_styles.py` compiles a `tailwind.css` beside `theme.json` to `assets/tailwind.css`, once, during the upload.
A plugin is JavaScript that the CLI runs on the server, and a source or an import may name any file. `check()` there admits a fixed list of these rules.
A theme may bring plugins of its own as files in the folder `plugins`, but only from a superadmin and while `Installation.allows_theme_plugins` is on. They run with the rights of Chapisho.
`Installation` holds the settings for all sites in one row. Read it with `Installation.present()`; superadmins change it on the page "Themes" of the global administration.
`TAILWIND_CLI_VERSION` names one release for that reason. After a change, `tests/test_theme_uploads.py` names the rules that are new in the CLI.
The download of a theme of Chapisho gets another name in its `theme.json`, so that somebody can upload it again.
Every page has a budget of steps in `theme.py`, which loops, templates and filters take from.
A filter that is new to `FILTERS` there must not multiply sizes; `tests/test_theme.py` holds the attacks.
The address of a post is its slug and its `code`, such as `/my-post-k3f9/`, or the code alone.
The code finds the post, and any other slug in front of it redirects.
`Post.is_unlisted` takes a post out of every list, feed and the sitemap. Its address ends with the longer `Post.secret` then.
`EntryQuerySet.public()` leaves such posts out. `reachable()` includes them, for the page and the card of the post and for the studio.
`find_entry()` in `addresses.py` finds them only for a caller that passes `with_unlisted`. They have no Markdown version and neither send nor accept webmentions.
Versions do not hold this choice, so a restoration never makes a post public.
`Post.password` puts a form in front of an unlisted post, the template `password` of the theme, which gets nothing about the post.
`<package>/passwords.py` remembers a reader in a cookie, whose signature contains the password.
It admits five wrong passwords per hour from one address for one post, and stores a hash of the address.
The password is stored as a hash of `make_password()`, so the studio cannot show it.
`studio/_password.html` is the field for a new one, with a box that removes the present one.
`assets/js/reveal.js` shows the input.
`Site.password`, a hash too, protects a whole blog, through `SitePasswordMiddleware` in `<package>/site_password.py`.
A new route of the blog asks for the password, unless one of the sets there names it.
Feeds, the sitemap, cards and webmentions answer 404 then. An unlisted post stays open, or asks for its own password alone.
`site_data()` gives a theme the name of the site alone until the reader knows the password. `site.feed_url` may be empty.
`open_entries()` in `announcing.py` leaves such a blog out, so other sites learn that its posts are gone.
`Site.start_page` puts a page at `/`. `home()` in `blog.py` shows it, and `latest()` lists the posts at `/blog/` then.
`Page.is_start_page` is false while readers cannot open the page, and the posts return to `/`.
Its title is a name for the studio, so themes show no heading if `entry.is_start_page` is set. Shared links and the Markdown version name the site instead.
`entry["address"]` stays the slug, for the card and the Markdown version.
A page has its slug alone. `PageAddress` holds each one it was published under, and old ones redirect. `Entry.take_address()` keeps both kinds apart.
`<package>/tags.py` edits and deletes tags. A tag keeps its address, `/tag/<slug>/`, and `/archive/` lists all posts.
A theme gets `tag.description` as HTML, which may be empty. Search engines get its words instead of those of the site.
Site, tag and series inherit `description` from `Described`. It holds the JSON of the editor, with paragraphs, formats and links alone.
`descriptions.py` holds its form field, and `assets/js/editor/description.mjs` its small editor, the element `<description-editor>`.
The browser starts that element itself, also after a swap by htmx. Its box has no `id`, since htmx would copy its `style`.
`TOOLBAR_TEXTS` and `TOOLBAR_ICONS` there list what the toolbar shows in both editors.
`<package>/series.py` edits, orders and deletes series. A post belongs to one `Series` at most, and its first publication there adds it at the end. Only published parts have a place.
`usable_series()` in `details.py` leaves out a series whose posts are all hidden from the account, as `suggested_tags()` does with tags.
The lists of tags and series count posts that have them in the draft alone too, so none of them counts as unused. A renamed or deleted tag raises the `revision` of these drafts.
The content stores the place of the box alone, as the node `series`. `series_box()` in `theme_data.py` finds the parts that readers can open.
`content.render()` puts the box at the end if the text holds none and `Series.shows_box` is on. Lists leave it out, feeds and Markdown get a link to `/series/<slug>/`.
Each part shows the others, so `renew_entries()` renews all parts of a series. A post that changes its series needs it for the former one too.
Versions do not hold the series, since a restoration would change the pages of other posts.
`<package>/feeds.py` serves Atom and JSON feeds of the site, of each kind, tag and author, with the whole text.
`Entry.updated_at` dates the last change that readers saw, and `entry.draft.updated_at` the last one of the draft.
`sharing_tags()` in `blog.py` describes a page to search engines and other sites. `/sitemap.xml` and `/robots.txt` are there too.
`html-to-markdown` turns the HTML of `content.py` into Markdown, so a new node type needs one renderer only.
`<package>/markdown_pages.py` serves that Markdown under `/<address>.md`, to AI bots and in `/llms.txt`, on sites that chose Support. It names the author by the rule of `author_of()`.
`AIBotMiddleware` in `<package>/bots.py` follows `Site.ai_bots`. Its bot list comes from django-bots, so update that package regularly.
`EDITOR_TEXTS` in `writing.py` lists every text of the editor, so one catalogue holds all translations.
`EDITOR_ICONS` names the Lucide icons that these scripts show. A test compares both lists with them.
Links to the editor carry `hx-boost="false"`, because its modules run once per page load.
`<package>/images.py` admits, stores and shows uploaded images.
An upload loses its metadata before it reaches `MEDIA_ROOT`. Photos are scaled to 2560 pixels.
`<package>/image_texts.py` reads the description and the credit from it before, and no broken metadata refuses an image.
`images.store()` returns the image that is already there if the cleaned file is the same. It compares only what the account may use.
`Image.fingerprint` finds it, and the task `fingerprint_images` fills in older ones.
django-pictures then writes AVIF variants in a task; until they exist, pages show the original.
Its template tag assumes a grid of columns, so `<package>/content.py` renders `<picture>` itself.
`<package>/media.py` lists the images, as tiles or rows, and deletes unused ones.
Each image there shows the number of its uses; its dialog names them.
Images from other sites, `Image.is_fetched`, belong to their blocks. The media page and the picker leave them out.
An upload of the same image makes it one of the media. The task `prune_fetched_images` deletes those that nothing shows for a day.
A description and a credit belong to the image, a caption to its use in a post. Contents store no description.
Readers see the credit after the caption, through `Renderer.caption()` or, for a cover, `caption.liquid` of the theme.
A credit is a name alone. The word before it is the text `credit` of the theme, from `credit_label()` in `theme_data.py`. Feeds and Markdown write "Photo:".
`image_credits()` in `blog.py` names the credits for search engines, as schema.org's `ImageObject`.
`Image.texts_changed_at` dates a post in the feeds anew, so that feed readers load the correction.
`media.edit_image()` changes both, in one dialog on the media page and in the editor, where `details.mjs` opens it.
`may_edit_texts()` in `media.py` locks these texts while readers see the image in a place that the account may not edit.
A repeated upload fills empty texts only if this function allows it.
The label "Alt text missing" lies on each image of the editor without a description, and opens the same dialog.
`assets/js/lightbox.mjs` shows the images and the cover of a post large, in a `<dialog>`. `lightbox()` in `blog.py` loads it on pages with images, for every theme.
It finds each image by its address, so the HTML of `content.py` and of a theme needs nothing for it. Images in links and in blocks for HTML stay out.
In a list, `.h-entry` keeps the posts apart. The words come from the `<figcaption>`, and the credit from `lightbox()`, since the caption of a gallery names all of them together.
A theme sets the variables `--lightbox-*` of `assets/css/lightbox.css`. Its rules stand in no layer, so those of a theme for the classes must do the same.
`Site.requires_alt_texts`, on by default, refuses to publish or submit an entry with such an image, through `check_alt_texts()` in `publishing.py`.
Only images that somebody placed count, not those that belong to a link. The settings page "Writing" holds the switch.
Code that adds an image to a content locks its row through `images.lock_for_use()`, so no deletion comes between.
`Access.may_edit(entry)` and `Access.may_publish(entry)` decide about one entry.
`Access.posts()` and `Access.pages()` hold what the studio may show the account.
Changes that must not overlap lock their site with `select_for_update(no_key=True)`. Without the option, every new row that refers to the site would wait too.

`GET /tls/ask?domain=<host>` answers 200 for the studio's host and every site's domain.
Caddy asks there before it requests a certificate:

```caddyfile
{
    on_demand_tls {
        ask http://web:8000/tls/ask
    }
}

https:// {
    tls {
        on_demand
    }
    # Images may have 25 MB. Django writes a larger body to the disk before a view can refuse it.
    request_body {
        max_size 30MB
    }
    reverse_proxy web:8000
}
```

`docker/compose-complete.yaml` holds the labels for [caddy-docker-proxy](https://github.com/lucaslorentz/caddy-docker-proxy), which replace this Caddyfile and serve the pages from files.
Its header names what the Caddy container needs. `/data/pages/.static` keeps the static files of the last releases for them.
The plugin sorts blocks by their content, so each `handle` has a number in front.
`docker/Caddyfile` has the same rules for a Caddy outside of Docker, with the folder of `docker/compose-own-proxy.yaml`. A test compares both.
`CHAPISHO_FOLDER` names another folder for both. Debian still has Caddy 2.6, so these rules must load there.
Caddy runs the matchers of a set in any order. A file named by a regular expression therefore needs both in one `expression`.
`docker/compose-tailscale.yaml` serves the studio on a tailnet alone. Its labels close each public connection that asks for the studio.
Django normalizes a host name and Caddy does not, so these labels also refuse names with a dot at the end or in Unicode.

## Commands

Run everything through mise. It pins Python and uv.

```bash
mise run bootstrap       # first setup: .env, dependencies, database, CSS, git, pre-commit hook
mise run upgrade         # upgrade all dependencies
mise run runserver       # granian (ASGI), Tailwind and worker; Ctrl-C stops all
mise run migrate
mise run makemigrations
mise run shell           # Django shell with the models imported
mise run worker          # run queued tasks and enqueue scheduled ones
mise run manage <args>   # any other manage.py command
mise run lint            # pre-commit: ruff, ty, django-upgrade, djade, license markers
mise run license --fix   # add the SPDX marker to files that lack it
mise run check           # ruff and ty alone, on tracked and untracked files
mise run test            # test suite with coverage, without the browser tests
mise run test-browser    # browser tests in Chromium
```

Run ruff and ty through `uv run` or `mise run check`, never bare.
A bare `ruff` or `ty` resolves through `PATH` and can be another version than `uv.lock` pins.
pre-commit and CI run the locked one, and editor extensions find it in `.venv`.

## License markers

Source files name their license in an SPDX line near the top: `SPDX-License-Identifier: AGPL-3.0-or-later`.
A copied file keeps its license statement only through this line.
`.mise/tasks/license` checks the package, `tests/`, `assets/js/`, `.mise/tasks/`, `docker/` and `manage.py`.
Add directories or files to the check in `pyproject.toml`, such as `[tool.license]` with `extra-paths = ["assets/css"]`.
An extra path that does not exist or lies outside the project stops the check.
In a git repository the check leaves out ignored files, such as the built `tailwind.css`.
The line follows a shebang or a build directive.
Django templates carry it as a `{# #}` comment in front of their first line, so it renders nothing.
Files of a type without comments, such as JSON or images, carry none.
pre-commit runs the check; `mise run license --fix` adds missing lines, also to new migrations.
After a change of the license, `--fix` replaces the license each line names.

## Done means checked

Run `mise run lint`, `mise run test` and `mise run test-browser` before calling a change done.
All three run in CI on every pull request.
CI also builds the Docker image.

## Version

The version comes from the git tag, such as `v1.2.0`, through hatch-vcs.
`<package>.__version__` reads it from the package metadata of the editable install.
Without a tag the version is `0.0.0`.

## Configuration

Settings read the environment through environs, following the 12-factor approach.
`.env` holds local values and is ignored by git.
settings.py reads it, not mise, so a variable set in the shell wins over `.env`.
Variables for uv or mise themselves have no effect there.
Add new settings as environment variables with a development default.
Do not add a second settings module per environment.

The database is PostgreSQL, through psycopg 3.
`DATABASE_URL` defaults to `postgres:///<package>` over the local Unix socket.
`mise run manage createdb` creates that database.
`mise run bootstrap` calls it and then migrates.
Tests need a running PostgreSQL server and the CREATEDB privilege.
Django's connection pool is on; `DATABASE_POOL=false` turns it off for PgBouncer in transaction mode.
Each process holds 1 to 10 connections, set by `DATABASE_POOL_MIN_SIZE` and `DATABASE_POOL_MAX_SIZE`.
Under ASGI each concurrent sync view holds one, so the maximum caps concurrent requests per process.

`EMAIL_URL` configures email and defaults to `console:`.
`<package>/email_url.py` turns it into the `MAILERS` setting.
Django 6.1 deprecates the `EMAIL_*` settings, so settings.py sets none of them.
`DEFAULT_FROM_EMAIL` and `SERVER_EMAIL` set the sender addresses.
Without them, `?_default_from_email=` and `?_server_email=` in `EMAIL_URL` do.
Only addressed accounts send mail, so settings.py silences Django's deploy check `mail.E001`.
For them, the deploy check `ithibati.E001` refuses a development backend such as `console:`.

The default cache is Django's `DatabaseCache` in the table `django_cache`.
`migrate` creates it through a pre_migrate receiver in `<package>/cache.py`.
The table exists before the first migration runs, so data migrations may use the cache.
The table is UNLOGGED: writes skip the WAL, and a crash empties it.
Standbys do not replicate UNLOGGED tables, so read replicas cannot serve the cache.
It holds up to 10000 entries; `CACHE_URL=db://django_cache?max_entries=N` changes that.

## Logging

structlog formats every record, through django-structlog and `<package>/log_config.py`.
`LOG_FORMAT` is `json` or `console`; the default is `console` in `DEBUG` and `json` otherwise.
`LOG_LEVEL` defaults to `INFO`.
JSON output is one object per line on stderr, with `request_id` and `user_id` bound per request.
There is no access log: request start, 2xx and 3xx log at `DEBUG`, 4xx at `WARNING`, 5xx at `ERROR`.
A request line holds only the method and the path, without query string, user agent or client address.
`log_config.request_without_query` applies the same to request objects from Django's own loggers.
Tasks log only failures; a task's records carry the `request_id` of the request that enqueued it.
That hand-over uses the second database cache, `django_structlog`.
Management commands keep their own log files under `logs/`.

## Frontend

Pages are rendered on the server.
htmx adds interactivity; there is no JavaScript build step in development and no SPA framework.
htmx 4 and its hx-sse extension are vendored in `assets/vendor/htmx`.
`mise run update-htmx <version>` replaces them after checking the npm checksum.
Both load without `defer`, so htmx starts at `DOMContentLoaded`, after hx-sse registered.
Deferred, htmx starts in a timer that can run first, and a stream then never connects.
Lexical, the base of the editor, is vendored in `assets/vendor/lexical` as one module.
`mise run update-lexical <version>` builds it from npm with esbuild, without Node.js.
`EXPORTS` in that task lists the names the editor may import; add a name there first.
django-htmx provides `request.htmx` and, in `DEBUG`, shows error pages for failed htmx requests.
Do not use its `{% htmx_script %}` tag: it loads the htmx bundled with django-htmx.
htmx 4 passes attributes to descendants only with the `:inherited` suffix, as in `hx-boost:inherited`.
`assets/js/scroll.js` keeps the scroll position when a form leads back to its page.
A view whose answer stands at the top sends `HX-Reswap: innerHTML show:top` instead.
Messages float above the page, so they need no scrolling.
A screen reader follows `#messages` only while the element stays, so `hx-select-oob` names `#messages:innerHTML`.
`assets/js/select.js` loads the page anew if an answer lacks the part that `hx-select` names.
`studio/_skip_link.html` is the first element of a page with a navigation. It leads the keyboard to `#content`, and so do the links of the themes.
A list whose rows can be selected includes `_select.html` in each row and `_selection.html` once. With `selection_url`, `_list.html` loads `assets/js/selection.js`. `lists.selected()` reads the keys. `_delete_selected.html` is its button that deletes.
`_move_buttons.html` holds the arrows of a list that somebody orders. Its `key` gives each one an `id`, so htmx keeps the focus after a move.
The folders of the media page are in `folders.py`. A folder changes no address of an image.
`assets/js/editor/picker.mjs` opens the dialog with the images of the media page. `media.choose_images()` renders its content.
`assets/js/failure.js` shows a message after a request without an answer and after a 5xx answer. The page stays as it is.
A form that saves each change goes back to what is stored then. Its `hx-trigger` starts with `change`, which the script looks for.
`assets/js/csrf.js` sets the `X-CSRFToken` header on every htmx request from the `csrftoken` cookie.
Do not replace it by `hx-headers` on `<body>`. `login()` rotates the token, also for pages open in other tabs.
A token fixed in such a page then gets a 403 response.
The script also removes the field `csrfmiddlewaretoken`, which Django prefers to the header.
Keep `CSRF_COOKIE_HTTPONLY` off, so `csrf.js` and `editor/data.mjs` can read the cookie.
Every page sets that cookie, which makes responses vary on `Cookie`.
`CONTENT_SECURITY_POLICY` in settings.py sets the Content Security Policy.
Outside `DEBUG` responses enforce it, unless a view overrides it with `csp_override`.
In `DEBUG` responses only report violations in the browser console.
django-htmx shows the error page of a failed htmx request through `eval()` and inline styles.
Scripts and styles load only from the site's own origin.
The policy blocks inline `<script>` elements, `style` attributes, `javascript:` URLs and `eval()`.
Put JavaScript into a file under `assets/js/` and load it with `{% static %}`.
htmx attributes that evaluate JavaScript need `CSP.UNSAFE_EVAL` in `script-src`.
Examples are `hx-on` and event filters in `hx-trigger`, such as `click[ctrlKey]`.
A nonce does not help with boosted links: the browser keeps the first page's nonce.
The browser tests fail on any violation of the policy.
htmx 4 swaps 4xx and 5xx responses, and requests time out after 60 seconds.
Tailwind CSS comes from django-tailwind-cli, which needs no Node.js.
Its source is `<package>/styles/app.css`, which defines the accent colour once for light and dark.
Templates use `accent`, `accent-strong` and `on-accent`, never a palette colour, for buttons and links.
A button that deletes asks first, in a `popup-panel` that names the effect, unless one step in the same place brings the thing back.
Links, invitations, pictures and the failures of tasks therefore go at once, with `_remove_button.html` in a list.
The heading of a page uses `page-title`, and the frame around the rows of a list `list-box`.
Error messages use the class `error-message`. The icon buttons at the end of a row use `row-button`, and what they open `popup-panel`. `studio/_state.html` shows the state of an entry. Menus and toolbars above a page use `popup`, and the entries of a menu `menu-item`.
Tailwind also reads `assets/js/editor`, so its scripts give their elements classes as templates do.
The elements that Lexical creates get theirs from `theme` in `editor.mjs`.
`assets/css/editor.css` holds only what classes express badly, such as the columns of the text and its caret.
The buttons of these bars are icons with a `title` and an `aria-label`, in a `tool-group` each, which draws the line to the next group.
Browser tests find the parts of the editor by role, label or attributes such as `data-block`, never by a class.
`base.html` enables `hx-boost` for the whole page.
`_wordmark.html` shows the name in the sidebar and above the cards of `registration/card.html`.
It holds outlines of IBM Plex Sans Bold and a dot in the accent colour, as Sikio's wordmark does.
`assets/images/app-icon.svg` holds the same outlines; `icon-*.png` and `apple-touch-icon.png` are rendered from it.
`favicon.svg` holds the c and the dot, with colours for light and dark; `favicon.ico` is rendered from it.

The project runs on ASGI, under granian: `runserver` in development, `runprodserver` in production.
Both commands come from `django-granian-asgi`, which stands before `django.contrib.staticfiles` in `INSTALLED_APPS`.
Write views as sync functions unless they wait, such as a server-sent event stream.
`mise run runserver` keeps the terminal on stdin, so `breakpoint()` stops in a view.

The template builtins include `i18n`, `static` and `lucide`.
Templates use them without `{% load %}`.

## Product site

`docs/` holds the site for chapisho.org, built with Zensical from `zensical.toml`.
`mise run serve-docs` shows it locally, and `mise run build-docs` fails on any warning.
`site-theme/home.html` is the landing page. `docs/assets/js/slash-menu.js` makes its contents a slash menu.
A new section there belongs into `sections`, with the words that find it.
The site loads nothing from other servers, so its fonts lie in `docs/assets/fonts`.
`mise run screenshots` takes its pictures from the blog in `tests/screenshots.py`. Everything there is invented.
Run it after a change that these pictures show.
`.github/workflows/pages.yml` builds the site and publishes it on GitHub Pages.

## Management commands

Write commands as django-click functions with `@command()` from `<package>/management/base.py`.
`@command()` adds a rotating log file in `logs/`, the system checks and `--skip-checks`.
`@pass_logger` passes the command's logger in as `logger`.

```python
import djclick as click

from <package>.management.base import command, pass_logger


@command()
@click.argument("source")
@pass_logger
def main(logger, source):
    logger.info("importing from %s", source)
```

## Tasks

Tasks use Django's tasks framework, `django.tasks`.
Define them with `@task`, in the module they belong to, such as `mentions.py`.
`<package>/tasks.py` holds those for the upkeep, such as deleting old rows.
The default backend, `django_tasks_db.DatabaseBackend`, stores tasks for `mise run worker`.
`TASKS_BACKEND=django.tasks.backends.immediate.ImmediateBackend` runs a task inside `enqueue()`.

django-periodic-tasks schedules recurring tasks with cron expressions.
The schedules are rows of its `ScheduledTask` model. `administration.py` runs and pauses them, and changes their times.
`mise run worker` runs a scheduler thread that enqueues each schedule when it is due.
The scheduler checks every 15 seconds; `PERIODIC_TASKS_SCHEDULER_INTERVAL` changes that.
`<package>/schedules.py` lists the default schedules, in `TIME_ZONE`.
`migrate` creates each one whose task has no schedule.
A deleted default schedule returns with the next `migrate`. Disable it instead.
`prune_task_results` deletes finished results older than 14 days at 03:00.

`django.tasks` has no retries.
A worker killed during a task leaves its row `RUNNING`.
`fail_stale_tasks` runs every 15 minutes.
It marks a row `FAILED` with `StaleTaskError` after `TASKS_STALE_AFTER_MINUTES`, default 60.
A task still alive at that point overwrites `FAILED` when it ends.
Keep the limit above the runtime of the longest task.
Keep tasks short and idempotent.
Split long work into several tasks.

Every worker runs a scheduler.
Row locks with `SKIP LOCKED` keep two workers from enqueueing one schedule twice.

## Live updates

[django-pg-sse](https://github.com/oliverandrich/django-pg-sse) pushes server-sent events over PostgreSQL LISTEN/NOTIFY.
[Its docs](https://django-pg-sse.readthedocs.io/) cover the API, the [settings](https://django-pg-sse.readthedocs.io/en/latest/settings.html) and [deployment](https://django-pg-sse.readthedocs.io/en/latest/deployment.html).
This section covers the project's wiring.

`broadcast(topic, data)` sends after the current transaction commits; a rollback sends nothing.
`broadcast(..., immediate=True)` sends at once, even if the transaction rolls back.
It needs the setting `IMMEDIATE_DATABASE`; see [Sending now](https://django-pg-sse.readthedocs.io/en/latest/sending-now.html).
Render HTML from a template partial, such as `render_to_string("chat.html#message", context)`.
A page opens one stream for all its topics with `{% sse_attrs "a" "b" %}` from `{% load pg_sse %}`.
`user=True` adds the topic `user:<pk>` of a logged-in user.
The stream URL carries the position the page rendered at.
The first connect replays the events sent since, so none is lost while the page loads.
`StreamPositionMiddleware` in `MIDDLEWARE` reads that position before the view's queries.
`{% sse_scripts %}` in `base.html` retries a first connect that failed, such as during a deploy.
See [Replay](https://django-pg-sse.readthedocs.io/en/latest/replay.html).
htmx swaps each message; elements with `hx-swap-oob` or `<hx-partial>` update the page anywhere.

```python
def room(request, pk):
    messages = list(Message.objects.filter(room=pk))
    return render(request, "room.html", {"messages": messages, "topic": f"room:{pk}"})
```

```html
{% load pg_sse %}
<ul id="messages">{% for message in messages %}<li id="message-{{ message.pk }}">{{ message.text }}</li>{% endfor %}</ul>
<div {% sse_attrs topic %}></div>
```

```python
from django_pg_sse import broadcast

html = '<ul id="messages" hx-swap-oob="beforeend"><li id="message-7">Hi</li></ul>'
broadcast(f"room:{room.pk}", html)
```

`broadcast_json(topic, value, event="name")` sends JSON in a named event for client code.
htmx dispatches it as a DOM event on the stream element; `event.detail.data` holds the JSON.
Event names starting with `pg-sse:` are reserved for the package.

`can_subscribe()` in `<package>/events.py` decides who may read a topic.
`public:…` is open to every account, `user:<id>` to that user; every other kind stays closed.
Add a case for each new kind of topic, such as chat rooms with a membership check.
A refused topic gets a 403 with an empty body.
In `DEBUG`, django-htmx replaces the page with that error response, so the page turns blank.
It runs when a stream opens, so taking access away needs `close_streams(user=...)` or `close_streams(session=...)`.
Each closed stream receives an event named `closed`, and htmx reconnects through the check again.
Add `hx-sse:close="closed"` to a stream element that should stop instead.
Logging out closes the streams of that session.
Call `close_streams(user=...)` after a password change, so other sessions lose their streams.
Logging in as another user without logging out first closes nothing: Django drops the old session key without a signal.

Every event is stored, so a reconnecting browser receives the events it missed.
`EVENTS_RETENTION_HOURS` (default 24) sets how far back that reaches.
The task `prune_stream_events` in `<package>/tasks.py` deletes older events hourly.
A page can show an element before its stream delivers the same event, such as after the hub reconnects.
htmx 4 appends with `beforeend` without comparing ids, so guard the target:
`hx-swap-oob='beforeend target:"#messages:not(:has(> #message-7))"'`.
Each granian worker holds up to 2 + `PG_SSE["STREAM_CONNECTIONS"]` (default 4) connections for the streams.
They come on top of Django's pool.

## Accounts

Accounts sign in with passkeys only, through django-ithibati, the app `ithibati`.
[Its docs](https://django-ithibati.readthedocs.io/) cover the pages, settings and checks.
Every password is unusable, and `PasskeyBackend` is the only authentication backend.
`ITHIBATI["ORIGIN"]` is `SITE_URL`; passkeys are bound to its host.
The command `chapisho` in the image runs the management commands, through `<package>/__main__.py`. The guides name it in place of `manage.py`.
`chapisho claim` prints an invitation for the first account, which becomes a superuser.
Later accounts join through an invitation from a site's team page.
`<package>/invitations.py` adds a site and a role to ithibati's invitation, as a `SiteInvitation`.
A new account gets its role in the receiver of `invitation_accepted`; an existing one joins at `/studio/join/`.
A link counts only while its sender may invite to the site; `authorized()` there checks it.
Receivers also withdraw a person's open invitations when they lose the admin role of the site.
`urls.py` closes ithibati's `/studio/invitations/`, where any account could invite.
The task `prune_account_links` in `<package>/tasks.py` deletes expired invitations and address requests hourly.
A withdrawn invitation stops working at once, but these deletions spare it until it expires.
Accepted invitations stay as the record of who invited whom.
`manage.py createsuperuser` refuses through `AccountManager`, since its account would have no passkey.
`collectstatic` rewrites the imports of ithibati's `*.mjs` modules to hashed names.
`<package>/administration.py` holds the pages for superadmins alone: all accounts and the background tasks.
Its views use `@administration_view(page)`, which asks for a passkey confirmation and renews it with each request.
Nobody changes their own account there, so one superadmin always remains.
A new task needs a title in `TASK_TITLES` there, and a place in `REPEATED` if a scheduled task starts it at each run.
The sidebar counts the failed tasks until somebody deletes them on the page of failures.
`<package>/rhythms.py` turns the common times of a task into a cron expression and back.
Django's admin has no URL. It stays installed without autodiscovery, since two packages import from it.
A passkey sign-in counts as the confirmation that sensitive views ask for.
`ACCOUNT_IDENTITY` is `username` (default) or `email`; settings.py refuses anything else.
`User.USERNAME_FIELD` follows it. Choose it before the first account exists.
`username` and `email` are both unique and nullable, so one migration serves either mode.
`ithibati.E002` stops `migrate` while accounts lack the field `USERNAME_FIELD` names.
Addressed accounts receive invitations and address changes by mail, through `EMAIL_URL`.
`check --deploy` reports `ithibati.E001` for a development backend or a missing sender.
`<package>/templates/ithibati/` holds Tailwind versions of ithibati's pages.
Keep their data attributes and `{% csrf_attributes %}` in step with the package's templates.
The project app precedes `ithibati` in `INSTALLED_APPS`, so these templates win.
`<package>.test_runner.Baker` gives every baked account the identifier `USERNAME_FIELD` names.
Browser tests hold passkeys in Chromium's virtual authenticator, from `ithibati.testing.enrol`.
Signing out on all devices closes the account's streams, through a receiver in `<package>/events.py`.

## Tests

Tests use Django's test framework with django-test-plus and model-bakery.
The test runner in `<package>/test_runner.py` adds rich output.
It also swaps the manifest static storage for a plain one, so tests need no `collectstatic`.
It sets the default task backend to `ImmediateBackend`, so enqueued tasks run inside the test.
Write a failing test before a fix or a feature.

Browser tests drive Chromium through Playwright and carry the tag `browser`.
`mise run test` leaves them out; `mise run test-browser` builds `tailwind.css`, then runs only them.
After a change to the editor, run `tests.test_browser_editor` with `BROWSER=firefox` and `BROWSER=webkit` too.
`uv run python -m playwright install chromium` downloads the browser once.
They subclass `tests.browser.BrowserTestCase`, which fails a test on any uncaught page error.
Test a change to a template, CSS or JavaScript there; the test client sees no htmx.
`new_page()` opens a page in a context of its own, such as for a second user, with the same checks.
The live server speaks WSGI, where the stream view refuses, so `BrowserTestCase` aborts requests to `/studio/events/`.
A test of a stream runs against `manage.py runprodserver` and sets `block_streams = False`.

`tests/test_translations.py` fails while a text of the project has no German translation.
It needs the gettext tools and names the texts that are the same in both languages.

Tests of the page infrastructure, such as htmx, CSRF, the CSP and the login, use `tests/urls.py`.
It adds a page at `/` that renders `base.html` and one with a form, so the project may serve anything at its own `/`.
`tests/test_views.py` tests the project's own start page.

## Production

The Docker image runs `manage.py runprodserver`, granian over ASGI on port 8000, and migrates on start.
Before that it runs `check --deploy`, which stops the start on errors but not on warnings.
The image keeps uploads in the volume `/data`, at `/data/media` through `MEDIA_ROOT` and at `/data/themes` through `THEMES_ROOT`.
`backups.py` writes a dump of the database to `BACKUPS_ROOT` every night, `/data/backups` in the image, and keeps the last seven.
Its `pg_dump` comes from the image `postgres:18`, as in `docker/compose-complete.yaml`. Raise both together, and the client in `ci.yml`.
Caddy can read the whole volume, so no rule may serve more of it than the folders it names.
Every container, one-off commands included, mounts the same named volume, such as `-v app-data:/data`.
Without it, each container gets an empty volume of its own.
`docker/compose-complete.yaml` runs the image with every process the project needs.
Operators download this one file, and `docker/compose-tailscale.yaml`, `docker/compose-own-proxy.yaml` or `docker/compose-own-postgres.yaml` in addition, so none of them may need another file of the repository.
`release.yml` attaches them to the release and writes its version into the name of the image.
`docker/compose-build.yaml` builds the image from the repository instead.
It reads its settings and secrets from `docker/.env`, which git and the image leave out.
Its header lists the variables the deploy checks require.
CI starts it through `docker/smoke-test.sh` and checks `/health/ready` and the login page.
In the image, the app may write to `/data` and `/app/logs` alone. The smoke test checks that too.
A tag such as `v1.2.0` publishes the image to ghcr.io as `1.2.0`, `1.2` and `latest`, through `.github/workflows/release.yml`.
That workflow runs the jobs of `ci.yml` first and publishes nothing if one fails.
A pre-release tag such as `v1.3.0-rc.1` publishes only `1.3.0-rc.1`.
The image's build context holds no `.git`, so `release.yml` passes the tag's version as the build argument `VERSION`.
Deployments run behind Caddy, which terminates TLS and compresses pages.
Outside `DEBUG`, Django takes the scheme from the proxy's `X-Forwarded-Proto` header.
The proxy must therefore be the only way to reach the app.
A client that reaches the app directly could set the header itself.
`asgi.py` takes the address of a reader from `X-Forwarded-For`, which Caddy sends by itself.
It accepts the header only from the proxies in `TRUSTED_PROXIES`, by default those of private networks.
Without the header, all readers share the address of the proxy, and with it the limit of `passwords.py`.
Outside `DEBUG`, session and CSRF cookies are secure, and plain HTTP redirects to HTTPS.
`SECURE_HSTS_SECONDS` turns on HSTS and defaults to 0.
Browsers keep HSTS for its whole term, so the operator sets it.
Outside `DEBUG`, servestatic serves `STATIC_ROOT` and `MEDIA_ROOT` in front of Django, through `wrap()` of `django-static-bundle` in `<package>/asgi.py`.
`collectstatic` keeps only files with a content hash in their name, plus the manifest.
It writes `.br`, `.gz` and `.zstd` copies of each, and servestatic sends the smallest one the browser accepts.
Hashed static files get an immutable ten-year cache.
Media gets an `ETag` and `Cache-Control: no-cache`, so browsers revalidate; `wrap()` takes `media_max_age` to change that.
Media skips Django's middleware, so `wrap()` adds `nosniff` and a sandboxing CSP itself.
Media responses carry no `Access-Control-Allow-Origin`, so other origins cannot read them through `fetch`.
servestatic serves nothing outside `MEDIA_ROOT`.
A `STATIC_URL` or `MEDIA_URL` with a host, such as an S3 bucket, turns that part off.
`collectstatic` turns the editor and its imports into one file with esbuild, through the storage option `bundle`, see the [README of django-static-bundle](https://github.com/oliverandrich/django-static-bundle#readme).
In `DEBUG` and in the browser tests, the browser loads each module of the editor.
Reference static files only through `{% static %}`; a hard-coded `/static/...` path gets a 404.
In `DEBUG`, Django serves static files from the app directories without `collectstatic`.
Under `mise run runserver` they carry `Cache-Control: no-cache`.
A browser then fetches a rebuilt `tailwind.css` at once.
`runserver` without `--nostatic` serves them through Django's own handler, without that header.
`GRANIAN_*` environment variables configure granian, such as `GRANIAN_WORKERS`.
granian waits for open responses when it stops, and a server-sent event stream stays open.
`runprodserver` therefore kills a worker that has not stopped after 5 seconds.
`GRANIAN_WORKERS_KILL_TIMEOUT` overrides that.
`GRANIAN_BACKPRESSURE` limits the requests per worker that wait for Python. Open streams do not count.
granian's default is its backlog of 1024 divided by the workers.
While the queue is full, a new request waits for one second, then granian answers 503.
The argument `worker` starts the task worker from the same image.
Only the web process migrates, so start the worker after it.
On the first SIGTERM the worker finishes its current task, then exits.
Docker sends SIGKILL after 10 seconds, which leaves a longer task `RUNNING`.
Set the worker's `stop_grace_period` in Compose above the runtime of the longest task.
`SECRET_KEY` must be set outside `DEBUG`.
`<package>/checks.py` reports it as `settings.E001`.
`settings.E001` stops every command that runs the system checks, the worker included.
`SITE_URL` must be the public HTTPS origin outside `DEBUG`, such as `https://shop.example`.
`settings.E004` reports anything else.
It is a deploy check, so it stops `check --deploy` and with it the web start.
A process started without the entrypoint skips `check --deploy`.

`GET /health` answers `{"status": "ok"}` without touching the database.
`GET /health/ready` also checks the database and the cache, and answers 503 when one fails.
`<package>/health.py` answers both before host validation, the HTTPS redirect, sessions and CSRF.
A health check on the loopback therefore passes, although `HostMiddleware` knows no such host.
The image sets no `HEALTHCHECK`, because the worker serves no HTTP.
Set it on the web container only, for example:
`python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"`.
