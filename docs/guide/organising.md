---
description: Tags, series, pages, the archive and the search.
---

# Tags, series and pages

| Use | For | Example |
| --- | --- | --- |
| A tag | A topic that comes up again and again | `Walks`, `Books` |
| A series | Posts that belong together in a certain order | The parts of a travel report |
| A page | A text that is not one of your posts | An imprint, a page about you |

A post can have several tags, but belongs to one series at most.

## Tags

### Add a tag

Type a tag in the details of a post and press Enter or a comma.
While you type, Chapisho suggests tags that the blog already has.
A new tag exists once a post with it is published.

### The page of a tag

Each tag has a page at `/tag/<name>/` with its posts, the latest first.
It also has a [feed](../reference/addresses.md#feeds), so readers can follow this topic alone.

![The page of the tag Walks with its description and two posts](../assets/shots/tag-light.webp#only-light)
![The page of the tag Walks with its description and two posts](../assets/shots/tag-dark.webp#only-dark)

### Change or delete tags

The page **Tags** in the studio is for editors and admins.
It lists all tags with the number of their posts, drafts included.

- A click on a tag lets you change its name and write a description.
  The description stands on the page of the tag, and search engines can show it.
- A renamed tag keeps its address, so links to it still work.
- The filter **Without posts** finds tags that nobody uses any more.
  Select several to delete them together.
- Deleting a tag removes it from its posts. The posts stay.

## Series

### Start a series

1. Open the details of a post and choose **New series …** under **Series**.
2. Type a name for the series.
3. Publish the post. It is now the first part.
4. Choose the same series in the details of the next post.

Each post joins at the end of the series when you publish it.
Editors and admins can also create a series on the page **Series**, before there is a post for it.

### Order and description

The page **Series** in the studio is for editors and admins.
A click on a series opens its name, its description and its posts.
The arrows beside a post move it up or down.

![The series Harbour history in the studio: name, description, the switch for the box and three posts with arrows](../assets/shots/series-light.webp#only-light)
![The series Harbour history in the studio: name, description, the switch for the box and three posts with arrows](../assets/shots/series-dark.webp#only-dark)

A renamed series keeps its address.
Deleting a series leaves its posts in place.

### What readers see

A box at the end of each part links all published parts.
Type `/series` in the text to put the [box](blocks.md#series) elsewhere in this post.
To leave it out at the end of all parts, turn off **Show the box at the end of each post**.

The series also has a page of its own at `/series/<name>/`, with its description and the parts in their order.

## Pages

Only editors and admins can write pages, under **Pages** and in the same editor as posts.
A page differs from a post in a few ways:

- It does not appear among the latest posts, in the archive or in a feed.
- It has no tags and no series, and Chapisho does not share it on Mastodon.
- Its address is its title alone, such as `/imprint/`. If you change the address, the former one leads to the new one.

Readers find a page through a link, so add it to a [menu](look.md#menus).
A page can also be the [start page](look.md#start-page) of your blog.

## Find posts

### In the studio

The lists **Posts** and **Pages** have a search above them.
It reads titles and texts, drafts included.
It also finds other forms of a word and parts of words.

| Search | Finds |
| --- | --- |
| `ferry island` | Both words |
| `"ferry to the island"` | These words in this order |
| `ferry -island` | The first word without the second |
| `ferry or island` | One of the words |

Filters beside it show a single status, such as drafts or the trash, or a year or month.
Posts also have a filter for their kind.

### On the blog

`/archive/` lists all posts by year.

![The archive with the posts of a year, each with an icon for its kind and its date](../assets/shots/archive-light.webp#only-light)
![The archive with the posts of a year, each with an icon for its kind and its date](../assets/shots/archive-dark.webp#only-dark)

`/search/` searches the published posts and pages, by the same rules as in the studio.
You can link both in a [menu](look.md#menus).
