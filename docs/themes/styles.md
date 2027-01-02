---
description: The HTML of posts, Tailwind CSS in a theme, code, diagrams and the large view.
---

# Styles

## With plain CSS

Put a file into `assets` and link it in the layout:

```htmldjango
<link rel="stylesheet" href="{{ 'theme.css' | asset_url }}">
```

Inside the CSS, name fonts and images by their path from this file, such as `url("fonts/my-font.woff2")`.

## With Tailwind CSS

Put a `tailwind.css` beside `theme.json`:

```css
@import "tailwindcss" source(none);
@source "./templates";

@theme {
  --color-accent: #0f766e;
}

@layer components {
  .infobox {
    @apply my-6 rounded-lg border p-4;
  }
}
```

Chapisho compiles it during the upload, so you install nothing.
The result is `assets/tailwind.css`; link it as `{{ 'tailwind.css' | asset_url }}`.
Tailwind finds the classes in your templates.

The HTML of a post holds no Tailwind classes, so style it with rules such as `.infobox` above.

A theme can use the plugins `@tailwindcss/typography`, `@tailwindcss/forms` and `@tailwindcss/aspect-ratio`.
`@config`, `@reference`, other imports and any other `@source` are refused, also `@source inline()`.

??? note "Plugins of your own"

    A plugin is JavaScript that runs on the server.
    Only superadmins can upload a theme with one, while **Themes may bring code** is on in the global administration.
    Put the file into the folder `plugins` and load it with `@plugin "./plugins/name.js";`.
    It cannot load packages from npm.

## The HTML of a post

`entry.content` holds ordinary elements: headings, paragraphs, lists, `blockquote`, `pre`, `hr` and `figure`.
They have no classes of their own, except that code can be `wide` too, as `<pre class="wide">`.

A class tells what a block is:

| Class | Element |
| --- | --- |
| `image` | An image |
| `gallery` | Several images, in a `div` |
| `quote` | A quote with a source, a `figure` around the `blockquote` |
| `infobox` | An info box |
| `series` | The box with the parts of a series |
| `table` | A table, in a `figure` |
| `bookmark` | A link card |
| `video` | A video or the frame of another site |
| `social-post` | The card of a post from another network |
| `diagram` | A diagram |
| `custom-html` | HTML that somebody wrote |
| `credit` | The credit in a caption, with the word of the theme |

A second class tells where a block stands:

| Class | Meaning |
| --- | --- |
| `wide` | Wider than the text |
| `full` | As wide as the window |
| `left`, `right` | An info box, a table or the box of a series beside the text |

For a box beside the text, use `float`.
It has no effect inside a grid, so do not make the element around the content one.

The following sections show the HTML of each block.
Look at `assets/theme.css` of the theme **Plain** for a short set of rules for all of them.

### Images

```html
<figure class="image wide">
    <picture>
        <source type="image/avif" srcset="…" sizes="…">
        <img src="…" width="1600" height="1067" alt="A boat on the sand"
             loading="lazy" decoding="async">
    </picture>
    <figcaption>
        At noon · <small class="credit">Photo: <a href="…">Ada</a></small>
    </figcaption>
</figure>
```

Without smaller copies, there is no `picture` around the `img`, so write rules for `img`.
A gallery is always `wide` and has its images in a `div`:

```html
<figure class="gallery wide">
    <div>
        <picture>…</picture>
        <picture>…</picture>
    </div>
    <figcaption>Three days in May</figcaption>
</figure>
```

```css
.gallery > div {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 0.5rem;
}
.gallery img { width: 100%; height: auto; }
```

### Quotes

A quote without a source is a `blockquote` alone.
With a source, it looks like this:

```html
<figure class="quote">
    <blockquote><p>The sea is everything.</p></blockquote>
    <figcaption>Jules Verne</figcaption>
</figure>
```

### Boxes

```html
<aside class="infobox right">
    <h3>High tide</h3>
    <p>Twice a day.</p>
</aside>
```

```html
<nav class="series" aria-label="Series">
    <p>Series <a href="/series/coast/">Coast</a></p>
    <ol>
        <li><a href="/the-harbour-h2m7/">The harbour</a></li>
        <li aria-current="true">Low tide</li>
    </ol>
</nav>
```

A box beside the text needs some room, so move it there only on a wide screen:

```css
@media (min-width: 40rem) {
  :is(.infobox, .series, .table).left {
    float: left;
    width: 15rem;
    margin: 0.4rem 1.5rem 1rem 0;
  }
  :is(.infobox, .series, .table).right {
    float: right;
    width: 15rem;
    margin: 0.4rem 0 1rem 1.5rem;
  }
}
```

### Tables

```html
<figure class="table wide">
    <table>
        <thead>
            <tr><th scope="col">Tide</th><th scope="col" align="right">Metres</th></tr>
        </thead>
        <tbody>
            <tr><th scope="row">High</th><td align="right">3.4</td></tr>
        </tbody>
    </table>
</figure>
```

Without a header row, there is no `thead`.
A merged cell has `colspan` or `rowspan`.
In a row below one with `rowspan`, the first cell can be in the second column, so `:first-child` does not always mean the first column.
The attribute `align` stands at each cell of a column that is centred or at the right.
A rule with `text-align` for `td` or `th` overrides it, so limit such a rule to `th:not([align])`.

```css
.table { overflow-x: auto; }
.table table { width: 100%; border-collapse: collapse; overflow-wrap: normal; }
.table :is(th, td) { padding: 0.4rem 0.75rem; border-bottom: 1px solid; }
.table th:not([align]) { text-align: left; }
```

With `overflow-x`, a wide table scrolls on a phone, and the page does not.

### Link cards

```html
<figure class="bookmark">
    <a href="https://example.org/tides/">
        <span>
            <strong>How tides work</strong>
            <span>The moon and the sea.</span>
            <span>example.org</span>
        </span>
        <img src="…" width="600" height="400" alt="" loading="lazy" decoding="async">
    </a>
</figure>
```

### Videos and frames

Before a click, a video is a link with a preview image:

```html
<figure class="video">
    <a href="https://www.youtube.com/watch?v=…" data-provider="youtube">
        <picture>…</picture>
        <span>YouTube: A day at the sea</span>
    </a>
    <small>A click loads the video from YouTube.</small>
</figure>
```

After it, an `iframe` stands in place of the image, and the figure gets the class `playing`.
Give the frame its shape:

```css
.video iframe {
  display: block;
  width: 100%;
  height: auto;
  aspect-ratio: 16 / 9;
  border: 0;
}
```

The frame of another site has the classes `video` and `frame`.
Before a click, it holds a `div` with the class `overlay`.
This has a button, a hint and perhaps a title.

### Posts from other networks

```html
<figure class="social-post">
    <p>
        <img src="…" width="96" height="96" alt="" loading="lazy" decoding="async">
        <a href="…"><strong>Grace</strong></a>
        <span>@grace@example.social</span>
    </p>
    <blockquote><p>Lovely light today.</p></blockquote>
    <div class="images"><picture>…</picture></div>
    <figcaption><a href="…">17 May 2026 · View on example.social</a></figcaption>
</figure>
```

Without images, it can hold a link with the class `preview`, which shows the page that the post recommends.
A video in the post is a link with the class `play`.
A content warning puts the words into `<details>`.

A button below the source loads the original.
An `iframe` then takes the place of the words, so give it a width:

```css
.social-post iframe { display: block; width: 100%; border: 0; }
```

## Light and dark

Chapisho has no switch for it.
Follow the system of the reader:

```css
:root {
  color-scheme: light dark;
  --text: light-dark(#27272a, #e4e4e7);
  --background: light-dark(#ffffff, #18181b);
}
body { background: var(--background); color: var(--text); }
```

`light-dark()` takes the first colour for a light system and the second for a dark one.
With Tailwind CSS, the variant `dark:` does the same.
A button that lets readers choose needs [a script](javascript.md#a-switch-for-light-and-dark).

## Code

The code of a post is a `pre` with a `code` in it, and each part has a class for its colour:

```html
<code class="language-python"><span class="code-keyword">return</span> …</code>
```

| Class | Part |
| --- | --- |
| `code-keyword` | Words of the language, such as `if` and `return` |
| `code-comment` | Comments |
| `code-string` | Texts |
| `code-number` | Numbers and fixed values |
| `code-name` | Names of functions, classes and elements |
| `code-attribute` | Attributes and variables |
| `code-inserted`, `code-deleted` | New and removed lines in a `diff` |

A theme can colour only some of them:

```css
pre { overflow-x: auto; padding: 0.75rem; }
.code-keyword { color: light-dark(#7c3aed, #c4b5fd); }
.code-string { color: light-dark(#15803d, #86efac); }
.code-comment { color: light-dark(#71717a, #a1a1aa); font-style: italic; }
```

### The button that copies

Chapisho puts a button on each piece of code that copies its text.
It works in every theme, and stands at the right end of the first line.
The button is a little higher than a line, so give `pre` a padding of at least `0.5rem`.

These variables on `pre` change its look:

| Variable | For | Without it |
| --- | --- | --- |
| `--copy-code-text` | The icon | The colour of the code |
| `--copy-code-background` | The area behind the icon | Transparent |
| `--copy-code-hover` | The same under the mouse | A light tone of the icon |
| `--copy-code-radius` | The corners | `0.375rem` |

## Diagrams

[Pele](https://pele.run) draws the diagrams on the server, so readers get an SVG and no script.
Without any styles, a diagram takes the colours of the text and the page around it.

Variables on `.diagram` change that:

```css
.diagram {
  --pele-accent: light-dark(#0f766e, #5eead4);
  --pele-surface: light-dark(#f0fdfa, #134e4a);
  --pele-font: Georgia, serif;
  --pele-radius: 8px;
}
```

| Variable | For |
| --- | --- |
| `--pele-bg`, `--pele-fg`, `--pele-muted` | Background, text and quiet text |
| `--pele-surface`, `--pele-surface-alt`, `--pele-border` | Boxes, groups of boxes, and their borders |
| `--pele-line`, `--pele-accent`, `--pele-critical` | Lines, highlights and urgent tasks |
| `--pele-series-1` to `--pele-series-8` | The colours of charts |
| `--pele-font`, `--pele-font-mono` | The fonts |
| `--pele-title-weight`, `--pele-heading-weight`, `--pele-bold-weight` | How bold titles and bold words are |
| `--pele-radius` | The corners of the boxes |

Pele explains them on its page about [themes](https://pele.run/theming#variables), and also the [classes](https://pele.run/theming#classes) for single parts of a diagram.

## The large view of images

A click on an image of a post opens it large, above the page.
Arrows, keys and a swipe lead to the other images of the post.
Chapisho adds the script and the styles through `content_for_head`, so it works in every theme.

It opens for the images in `entry.content`, and for those that your template shows from `entry.cover` or `entry.images`.
An image inside a link has no large view, since a click follows the link.
The grid on the page **Photos** is an example.

In a list, give each post an element with the class `h-entry`.
The arrows then stay within one post.
Without the class, they lead through all images of the page.

### Colours and spaces

The large view is dark, also in a light theme.
These variables on `.lightbox` change its look:

| Variable | For | Without it |
| --- | --- | --- |
| `--lightbox-background` | The area behind the image | `#09090b`, nearly black |
| `--lightbox-text` | The caption and the icons | `#f4f4f5`, nearly white |
| `--lightbox-quiet` | The credit, the number of the image and a second line of text | `#a1a1aa`, grey |
| `--lightbox-button` | The circle behind an icon | Half-transparent black |
| `--lightbox-button-hover` | The same under the mouse | Half-transparent grey |
| `--lightbox-radius` | The corners of the image | `0` |
| `--lightbox-gap` | The space between the image, the caption and the edge | `1rem` |
| `--lightbox-font` | The font, written as for the property `font` | That of the page |

A light view for light systems and a dark one for the others:

```css
.lightbox {
  --lightbox-background: light-dark(#ffffff, #09090b);
  --lightbox-text: light-dark(#18181b, #f4f4f5);
  --lightbox-quiet: light-dark(#52525b, #a1a1aa);
  --lightbox-button: light-dark(rgb(255 255 255 / 0.7), rgb(0 0 0 / 0.5));
  --lightbox-button-hover: light-dark(#e4e4e7, #3f3f46);
  --lightbox-radius: 0.5rem;
}
```

`light-dark()` needs the line with `color-scheme` from [Light and dark](#light-and-dark).

### Single parts

For anything else, the parts have classes:

```html
<dialog class="lightbox">
  <div class="lightbox-strip">
    <figure class="lightbox-slide">
      <picture>…</picture>
      <figcaption class="lightbox-caption">
        <p class="lightbox-text">At noon</p>
        <p class="lightbox-credit">Photo: Ada</p>
      </figcaption>
    </figure>
  </div>
  <button class="lightbox-close">…</button>
  <button class="lightbox-previous">…</button>
  <button class="lightbox-next">…</button>
  <p class="lightbox-count">2 / 5</p>
</dialog>
```

Start each rule with `.lightbox`, so it wins over that of Chapisho.
With Tailwind CSS, write it outside of `@layer`.
This one puts the caption at the left:

```css
.lightbox .lightbox-caption { text-align: left; }
```

On the page, an image that opens has the class `lightbox-opener`.

## Classes for other sites

Other blogs read your pages after a webmention, by [microformats](https://microformats.org/wiki/microformats2).
Keep classes such as `h-entry`, `p-name`, `u-url`, `e-content` and `dt-published` when you change a template.
They need no styles.
