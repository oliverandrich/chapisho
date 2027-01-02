---
description: Every block of the editor with a picture, what it holds and how to use it.
---

# Blocks

Type `/` in an empty line, or press the plus beside it, and choose a block.
A shortcut does the same while you write: type it at the start of a line.

Most blocks have a bar, which opens with a click on the block:

| Icon | What it does |
| --- | --- |
| :lucide-square: :lucide-rectangle-horizontal: :lucide-move-horizontal: | As wide as the text, wider, or as wide as the window |
| :lucide-panel-left: :lucide-panel-right: | Puts an info box, a table or the box of a series at the left or right of the text |
| :lucide-arrow-up: :lucide-arrow-down: | Moves the block |
| :lucide-trash-2: | Deletes the block |

## Image

One image with a caption.

![The lighthouse as an image with a caption](../assets/shots/block-image-light.webp#only-light)
![The lighthouse as an image with a caption](../assets/shots/block-image-dark.webp#only-dark)

Drop a file into the block, or choose one from the media of the blog.
The pencil in the bar opens the alt text and the credit.
[Images](images.md) explains both.

## Gallery

Several images in a row, with one caption for all of them.

![Three images side by side in a gallery](../assets/shots/block-gallery-light.webp#only-light)
![Three images side by side in a gallery](../assets/shots/block-gallery-dark.webp#only-dark)

The plus in the bar adds images.
Point at an image to move it, to change its alt text or to remove it.

## Embed

A video, a post from Mastodon, Bluesky or X, a map and much more.

![A video with its preview image and its title](../assets/shots/block-embed-light.webp#only-light)
![A video with its preview image and its title](../assets/shots/block-embed-dark.webp#only-dark)

Paste the link, or the embed code that the other site offers.
The round arrow in the bar loads the content again.
[Embeds and HTML](embeds.md) lists what a link becomes.

## Link card

A page of another site, with its title, its description and its image.

![A card with the title, the description and the image of a page](../assets/shots/block-link-card-light.webp#only-light)
![A card with the title, the description and the image of a page](../assets/shots/block-link-card-dark.webp#only-dark)

Paste the address of the page, and Chapisho fetches the rest.
You can change the title and the description.

## Quote

Somebody else's words, with a source if you like.

![A quote with its source below](../assets/shots/block-quote-light.webp#only-light)
![A quote with its source below](../assets/shots/block-quote-dark.webp#only-dark)

**Shortcut:** `>` and a space.

A quote can have several paragraphs and lists.
Type `/source` in its last line to name the source.
Press Enter in an empty line to leave the quote.

## Info box

Something beside the main text, such as opening hours or a hint.

![A box with a heading and a paragraph](../assets/shots/block-info-box-light.webp#only-light)
![A box with a heading and a paragraph](../assets/shots/block-info-box-dark.webp#only-dark)

A box holds paragraphs, lists and headings.
With the bar, it can also stand at the left or right of the text.
Press Enter in an empty line to leave the box.

## List

Items in no particular order.

![A list with three items](../assets/shots/block-list-light.webp#only-light)
![A list with three items](../assets/shots/block-list-dark.webp#only-dark)

**Shortcut:** `-` and a space.

Tab moves an item one level in, Shift and Tab move it back.

## Numbered list

Steps or a ranking.

![A list with three numbered steps](../assets/shots/block-numbered-list-light.webp#only-light)
![A list with three numbered steps](../assets/shots/block-numbered-list-dark.webp#only-dark)

**Shortcut:** `1.` and a space.

Tab works here as in a list without numbers.

## Code

A piece of code that keeps its spaces and lines.

![Four lines of Python with the choice of the language at the top right](../assets/shots/block-code-light.webp#only-light)
![Four lines of Python with the choice of the language at the top right](../assets/shots/block-code-dark.webp#only-dark)

**Shortcut:** ```` ``` ```` and a space, or ```` ```python ```` and a space for a language.

Choose the language at the top right.
The editor and the blog then colour the code.
The colours on the blog belong to its theme, so they may differ from those in the editor.
A block with more than 6,000 characters stays in one colour.

On the blog, a button at the top right copies the code.
It needs HTTPS, as browsers allow no copying without it.

## Diagram

A drawing that Chapisho makes from text.

![The text of a flow chart with the drawing below](../assets/shots/block-diagram-light.webp#only-light)
![The text of a flow chart with the drawing below](../assets/shots/block-diagram-dark.webp#only-dark)

**Shortcut:** ```` ```mermaid ```` and a space.

Write the text in the language of [Mermaid](https://mermaid.js.org/), and the drawing below follows.
Pele draws it, and [its documentation](https://pele.run/compatibility#diagram-types) lists the kinds of diagrams and the differences from Mermaid.
The text is visible only while the block is selected.
Describe the diagram in the line below the caption, for people who cannot see it.

## Table

Rows and columns, with words, links and code in the cells.

![A table with the times of the tides and the bar above it](../assets/shots/block-table-light.webp#only-light)
![A table with the times of the tides and the bar above it](../assets/shots/block-table-dark.webp#only-dark)

A new table has three rows and three columns.
Tab goes to the next cell, and Shift and Tab go back.
Enter starts a new line in the cell.
The editor shows a full grid. On the blog, the theme decides how the lines look.

The bar has more buttons for a table:

| Icon | What it does |
| --- | --- |
| :lucide-text-align-start: :lucide-text-align-center: :lucide-text-align-end: | Aligns the column with the cursor, such as numbers to the right |
| :lucide-ellipsis: | Inserts or deletes rows and columns, merges or splits cells, and turns the header row and the header column on or off |

To merge cells, select them with the mouse, or with Shift and the arrow keys.
Then choose **Merge cells** from the menu behind the three dots.
The new cell keeps the words of all of them.
**Split cell** divides it again, and the words stay in the first cell.
A cell of the header row merges only with others of that row.

A small table fits at the left or right of the text.
One with many columns has more room if it is wide.
On a phone, a table that is too wide scrolls to the side.

A table that you copy from a web page or a spreadsheet becomes this block.
Merged cells stay merged, and images move below the table.

## Markdown

`/markdown` opens a window for a text in Markdown.
**Insert** turns it into the blocks of this page, at the place of the cursor.

| Markdown | What it becomes |
| --- | --- |
| Headings, paragraphs, lists, quotes, dividers | The same |
| Code between ```` ``` ```` | Code, with its language |
| Code with the language `mermaid` | A diagram |
| Tables | Tables, with the alignment of the columns |
| Images | Links to the image, since Chapisho loads none from there |
| HTML | Its text, with bold, italic and links |

The Markdown itself is not kept.
You edit the blocks like all others.

## HTML

HTML of your own, for what no other block can do.

![HTML with a progress bar and its preview below](../assets/shots/block-html-light.webp#only-light)
![HTML with a progress bar and its preview below](../assets/shots/block-html-dark.webp#only-dark)

Only editors and admins can add or change this block.
It may hold CSS and JavaScript too.
[HTML of your own](embeds.md#html-of-your-own) explains the limits.

## Series

The box with the parts of a series.

![The box with the three parts of a series](../assets/shots/block-series-light.webp#only-light)
![The box with the three parts of a series](../assets/shots/block-series-dark.webp#only-dark)

The box stands at the end of each part by itself.
Use this block to put it elsewhere in the text.
With the bar, it can also stand at the left or right of the text.
It stays empty until the post belongs to a [series](organising.md#series).
Pages have no such block.

## Divider

A line between two parts of a text.

![A thin line between two paragraphs](../assets/shots/block-divider-light.webp#only-light)
![A thin line between two paragraphs](../assets/shots/block-divider-dark.webp#only-dark)

**Shortcut:** `---` and a space.
