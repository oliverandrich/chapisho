---
description: The HTML of posts, Tailwind CSS in a theme, code, diagrams and the large view.
---

# Styles

## With plain CSS

Put a file into `assets` and link it in the layout:

```liquid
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
`@config`, `@reference`, and imports or sources of other files are refused.

??? note "Plugins of your own"

    A plugin is JavaScript that runs on the server.
    Only superadmins can upload a theme with one, while **Themes** in the global administration allows it.
    Put the file into the folder `plugins` and load it with `@plugin "./plugins/name.js";`.
    It cannot load packages from npm.

## The HTML of a post

`entry.content` holds ordinary elements: headings, paragraphs, lists, `blockquote`, `pre`, `hr` and `figure`.
These classes tell what a block is:

| Class | Element |
| --- | --- |
| `image` | An image |
| `gallery` | Several images, in a `div` |
| `quote` | A quote with a source, a `figure` around the `blockquote` |
| `infobox` | An info box |
| `series` | The box with the parts of a series |
| `bookmark` | A link card |
| `video` | A video or the frame of another site |
| `social-post` | The card of a post from another network |
| `diagram` | A diagram |
| `custom-html` | HTML that somebody wrote |
| `credit` | The credit in a caption, with the word of the theme |

These classes tell where a block stands:

| Class | Meaning |
| --- | --- |
| `wide` | Wider than the text |
| `full` | As wide as the window |
| `left`, `right` | An info box or the box of a series beside the text |

For a box beside the text, use `float`.
It has no effect inside a grid, so do not make the element around the content one.

Look at `assets/theme.css` of the theme **Plain** for a short set of rules.

## Light and dark

Chapisho has no switch for it.
Follow the system of the reader, such as with `color-scheme: light dark` and `light-dark()`.

## Code

Parts of code have the classes `code-keyword`, `code-comment`, `code-string`, `code-number`, `code-name`, `code-attribute`, `code-inserted` and `code-deleted`.

Chapisho puts a button on each piece of code that copies its text.
It works in every theme, and stands at the right end of the first line.
The button is a little higher than a line, so give `pre` a padding of at least `0.5rem`.
These variables on `pre` change its look:

`--copy-code-background`, `--copy-code-hover`, `--copy-code-text`, `--copy-code-radius`

## Diagrams

A diagram takes its colours from variables on `.diagram`:

```css
.diagram {
  --pele-bg: white;
  --pele-fg: black;
  --pele-accent: teal;
}
```

| Variable | For |
| --- | --- |
| `--pele-bg`, `--pele-fg`, `--pele-muted` | Background, text and quiet text |
| `--pele-surface`, `--pele-surface-alt`, `--pele-border` | Boxes and their borders |
| `--pele-line`, `--pele-accent`, `--pele-critical` | Lines and marks |
| `--pele-series-1` to `--pele-series-8` | The colours of charts |
| `--pele-font`, `--pele-radius` | Font and corners |

## The large view of images

It works in every theme.
These variables on `.lightbox` change its look:

`--lightbox-background`, `--lightbox-text`, `--lightbox-quiet`, `--lightbox-button`, `--lightbox-button-hover`, `--lightbox-radius`, `--lightbox-gap`, `--lightbox-font`

Around each post in a list, use an element with the class `h-entry`.
The arrows then stay within one post.

## Classes for other sites

Other blogs read your pages after a webmention, by [microformats](https://microformats.org/wiki/microformats2).
Keep classes such as `h-entry`, `p-name`, `u-url`, `e-content` and `dt-published` when you change a template.
They need no styles.
