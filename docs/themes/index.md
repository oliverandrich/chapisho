---
title: Your own theme
description: Making a theme of your own, from the download to the upload.
---

# Your own theme

A theme decides how a blog looks.
It is a folder with [Liquid](https://shopify.github.io/liquid/) templates, styles and texts, packed as a ZIP file.
You upload it in the studio, so you need no access to the server.

## Change an existing theme

The shortest way starts with one of the themes of Chapisho.

| Theme | Start page | Written with |
| --- | --- | --- |
| Default | Posts one below the other, with the date at the side | Tailwind CSS |
| Microblog | A narrow column for short posts | Tailwind CSS |
| Photos | A grid of pictures | Tailwind CSS |
| Plain | Posts one below the other, as simple as possible | One plain CSS file |

1. Open **Settings > Design > Look**, and download the theme.
2. Unpack the ZIP file and open `theme.json`.
   The theme is called `default-copy` there, or the same with the name of another one.
   Give it a name of your own.
3. Change the templates and styles.
4. Pack the folder as a ZIP file and drop it on **Upload a theme**.
5. Press **Preview** to see your blog in it, then **Use**.

The name consists of small letters, digits and hyphens, such as `my-theme`.
It identifies the theme: an upload with the same name is a new version of it.
A new version of the theme in use waits until you press **Take over**, and has a preview until then.

## What belongs into the folder

```text
my-theme/
├── theme.json          name and settings
├── tailwind.css        optional, compiled during the upload
├── templates/          one file for each kind of page
│   ├── layout.liquid
│   ├── timeline.liquid
│   ├── entry.liquid
│   ├── archive.liquid
│   ├── photos.liquid
│   ├── series.liquid
│   ├── search.liquid
│   ├── password.liquid
│   └── 404.liquid
├── locales/            the words of the theme, one file for each language
│   ├── en.json
│   └── de.json
└── assets/             styles, fonts and images
    └── theme.css
```

All templates in this list are required, except `search.liquid`.
Without it, the search uses the template of the default theme.
You can add more templates and use them with `render`.

`assets` takes CSS, TXT, WOFF and WOFF2, and images as SVG, PNG, JPEG, GIF, WebP, AVIF or ICO.
Beside the folders, a `LICENSE` and files that end in `.md` or `.txt` are fine.

The ZIP file may have 10 MB, and its content 30 MB in 300 files.

## The smallest theme.json

```json
{
    "name": "my-theme"
}
```

It can also declare [settings](settings.md) that people change in the studio.

A list of posts shows ten of them on each page.
`posts_per_page` changes that to a number from 1 to 50, such as 12 for full rows of three:

```json
{
    "name": "my-theme",
    "posts_per_page": 12
}
```

The name and description that the studio shows are in `locales`, as `theme_name` and `theme_description`.

## What a theme cannot do

- **No JavaScript.** A theme with a script is refused.
  Chapisho adds what videos, large images and other blocks need.
- **Nothing from other servers.** Fonts, styles and images belong into `assets`.
- **No `<style>` elements and no `style` attributes.** The browser ignores them on a blog.
  Put the rules into a CSS file.
- **No endless pages.** Each page has a budget of steps for loops and filters.
  Normal templates stay far below it.

## If something is wrong

The upload renders every kind of page with sample data.
If one fails, it names the file and the line, and nothing changes on your blog.

A theme can still fail later, with content that the samples do not have.
Readers then see that page in the default theme, and **Settings > Design > Look** shows the error.

## With an agent

A coding agent can write a theme for you.
Give it the theme that you downloaded and the address of this documentation as text:

- <https://chapisho.org/llms.txt> lists the pages, each as Markdown.
- <https://chapisho.org/llms-full.txt> holds all of them in one file.

## License

Chapisho itself is under the AGPL, but its themes are not.
Default, Microblog, Photos, Plain and the examples on these pages are under the MIT license.

- A theme that you write for Chapisho may stand under any license, and you can sell it.
  That holds too if you start with one of these themes.
- A copy of them brings a `LICENSE` file.
  Keep its text in your theme, and put your own license beside it.
- The font Mulish of the default theme is under the SIL Open Font License, and stays so in your copy.

## Where to read on

- [Templates](templates.md): the pages, the layout, tags, filters and translations.
- [Data](data.md): every value that a template gets.
- [Styles](styles.md): the HTML of posts, Tailwind CSS, diagrams and the large view.
- [Settings](settings.md): colours, choices, switches and images for the studio.
