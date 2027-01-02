---
description: The kinds of posts, the editor, its blocks and its keys.
---

# Writing

## Kinds of posts

You start a post on the page **Posts**.
The arrow beside **New article** offers the other kinds.
A post keeps the kind it starts with.

![The list of posts with the menu beside New article open: New note, New photo post and New link](../assets/shots/kinds-light.webp#only-light)
![The list of posts with the menu beside New article open: New note, New photo post and New link](../assets/shots/kinds-dark.webp#only-dark)

| Kind | What it is for |
| --- | --- |
| Article | A text with a title, an excerpt and, if you like, a cover image. |
| Note | A few sentences without a title. |
| Photo | One or more images. A title is optional. |
| Link | A page of somebody else, with your comment. Its title leads to that page. |

The start page of your blog shows an article with its title and its excerpt, and readers open it for the whole text.
Without an excerpt, Chapisho takes the first words.
Notes, photos and links appear there as a whole.

A link starts with the address of the other page.
Chapisho fetches the title, and you can change it.

A post needs a text, an image or a video before you can publish it.

## Blocks

Type `/` in an empty line, or press the plus beside it.
Go on typing to filter the list, such as `/quote`, and press Enter.
[Blocks](blocks.md) shows each one with a picture.

![The menu below a line with a slash, which lists all blocks with their icons and shortcuts](../assets/shots/slash-menu-light.webp#only-light)
![The menu below a line with a slash, which lists all blocks with their icons and shortcuts](../assets/shots/slash-menu-dark.webp#only-dark)

| Block | What it holds | Shortcut |
| --- | --- | --- |
| [Image](blocks.md#image) | One image with a caption | |
| [Gallery](blocks.md#gallery) | Several images | |
| [Embed](blocks.md#embed) | A video, a post, a map | |
| [Link card](blocks.md#link-card) | A page with its title, description and image | |
| [Quote](blocks.md#quote) | One or more lines and a source | `>` |
| [Info box](blocks.md#info-box) | Paragraphs, lists and headings in a box | |
| [List](blocks.md#list) | Items in no particular order | `-` |
| [Numbered list](blocks.md#numbered-list) | Steps | `1.` |
| [Code](blocks.md#code) | Code, coloured by its language | ```` ``` ```` |
| [Diagram](blocks.md#diagram) | A drawing made from text | ```` ```mermaid ```` |
| [Table](blocks.md#table) | Rows and columns | |
| [Markdown](blocks.md#markdown) | Turns a text in Markdown into blocks | |
| [HTML](blocks.md#html) | Code of your own, for editors and admins | |
| [Series](blocks.md#series) | The box with the parts of a series | |
| [Divider](blocks.md#divider) | A line | `---` |

For a shortcut, type it at the start of a line, followed by a space.

A click on a block opens a bar above it.
There you move the block, change its width or delete it.
Images, videos, frames, diagrams and tables can be wider than the text.
An info box, a table and the box of a series can also stand at the left or right of the text.

To name the source of a quote, type `/source` in its last line.

## Format text

Select some words, and a bar with icons opens.

![Three selected words with the bar above them: bold, italic, struck, code, heading, subheading, quote and link](../assets/shots/format-bar-light.webp#only-light)
![Three selected words with the bar above them: bold, italic, struck, code, heading, subheading, quote and link](../assets/shots/format-bar-dark.webp#only-dark)

| Icon | What it does |
| --- | --- |
| :lucide-bold: :lucide-italic: :lucide-strikethrough: | Bold, italic, struck |
| :lucide-code: | Code within a sentence |
| :lucide-heading-2: :lucide-heading-3: | Heading and subheading |
| :lucide-text-quote: | Quote |
| :lucide-link: | Adds or changes a link |
| :lucide-panel-right: | Turns a link that stands alone into a link card |

Markdown works while you type, such as `**bold**`, `*italic*` or `## Heading`.
[Keys](#keys) lists all shortcuts.
An address turns into a link by itself.

## Saving

Text and details save themselves after a short pause.
To save immediately, press Cmd and `S`, or Ctrl and `S` on Windows and Linux.
The top bar shows **Saved** once the server has everything.
Readers see nothing of it until you [publish or update](publishing.md).

If the server does not answer, the editor tries again.
Keep the page open until it shows **Saved**.

## One window at a time

Only one window can edit a post or page.
Another one shows who is editing it and since when, with the text to read.
It tells you as soon as the text is free.

The text is free once the editor is closed or left.
If a browser crashes or a laptop sleeps, that takes up to two minutes.

**Continue here** moves the editing to the present window.
You can always do that with your own windows, and editors and admins also with those of others.
The state saved last becomes a [version](publishing.md#versions) first.
The former window saves nothing any more, but its text stays there to be copied.

Meanwhile nobody can publish or delete the text elsewhere, or restore a version of it.

## The top bar

| Icon | What it opens |
| --- | --- |
| :lucide-eye: | **Preview**: the draft on the blog. Everybody with the link can read it for a week. |
| :lucide-history: | **Versions**: earlier states of the text |
| :lucide-sliders-horizontal: | **Details**: address, tags, date and everything else beside the text |

## Keys

| Key | Action |
| --- | --- |
| `/` | Insert a block, in an empty line |
| Cmd or Ctrl and `S` | Save now |
| Cmd or Ctrl and `B` | Bold |
| Cmd or Ctrl and `I` | Italic |
| Cmd or Ctrl and `U` | Underlined |
| Cmd or Ctrl, Shift and `X` | Struck |
| Cmd or Ctrl and `K` | Add a link to the selected words |
| Cmd or Ctrl and `Z` | Undo |
| Cmd or Ctrl, Shift and `Z` | Redo |
| Cmd or Ctrl and `A` | Select everything in a code block, an info box, a quote or the cell of a table. Press it again for the whole text |
| Tab | Go to the next cell of a table |
| Alt and F10 | Go to the bar of a code block, an info box or a table |

Everything else has Markdown instead of a key:

| Type | You get |
| --- | --- |
| `` `words` `` | Code within a sentence |
| `##` and a space | Heading |
| `###` and a space | Subheading |
| `>` and a space | Quote |
