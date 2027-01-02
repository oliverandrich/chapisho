---
title: Your own theme
description: Making a theme of your own, from the download to the upload.
---

# Your own theme

A theme decides how a blog looks.
It is a folder with [Liquid](https://shopify.github.io/liquid/) templates, styles and texts, packed as a ZIP file.
You upload it in the studio, so you need no access to the server.

There are two ways to start: with a copy of an existing theme, or with [an empty folder](first-theme.md).

## Change an existing theme

This is the shortest way.
Chapisho brings four themes:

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
5. Press **Preview** to see your latest posts in it, then **Use**.

The name consists of small letters, digits and hyphens, such as `my-theme`.
The names of the four themes above are taken.
An upload with the same name is a new version of the theme.
A new version of the theme in use waits until you press **Take over**, and has a preview until then.

## How a theme works

A theme holds templates, and Chapisho holds the content.
When somebody opens a page, Chapisho collects its data, such as the title and the text of a post.
The template of the page puts this data into HTML, and the layout puts the frame around it.

This line of a template shows the title of a post:

```htmldjango
<h1>{{ entry.title }}</h1>
```

A reader gets this HTML:

```html
<h1>Low tide</h1>
```

Chapisho keeps finished pages and makes them anew when their content changes.
So a page is the same for every reader, and a template cannot tell who reads it.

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
│   ├── search.liquid   optional
│   ├── password.liquid
│   └── 404.liquid
├── locales/            optional, the words of the theme in each language
│   ├── en.json
│   └── de.json
└── assets/             styles, fonts, images and scripts
    └── theme.css
```

[Templates](templates.md) explains each of these files.
You can add more templates and use them with `render`.

`assets` takes CSS, TXT, WOFF and WOFF2, and images as SVG, PNG, JPEG, GIF, WebP, AVIF or ICO.
Superadmins can add [scripts](javascript.md) as JS or MJS.
Beside the folders, a `LICENSE` and files that end in `.md` or `.txt` are fine.
The names of files may have letters from A to Z, digits, hyphens, dots and underscores, but no spaces.

The ZIP file may have 10 MB, and its content 30 MB in 300 files.

## The file theme.json

The name is all that it needs:

```json
{
    "name": "my-theme"
}
```

A list of posts shows ten of them on each page.
`posts_per_page` changes that to a number from 1 to 50, such as 12 for full rows of three:

```json
{
    "name": "my-theme",
    "posts_per_page": 12
}
```

`settings` declares what people can change in the studio, such as a colour.
[Settings](settings.md) has the details.

The name and description that the studio shows are in `locales`, as `theme_name` and `theme_description`.

## What a theme cannot do

- **Nothing from other servers.** Fonts, styles, images and scripts belong into `assets`.
- **No code in the HTML.** The browser ignores a `<script>` with code in it, and attributes such as `onclick`.
  [JavaScript](javascript.md) explains what works, and who can upload it.
- **No `<style>` elements and no `style` attributes.** The browser ignores them on a blog.
  Put the rules into a CSS file.
- **No endless pages.** Each page has a budget of steps for loops and filters.
  Normal templates stay far below it.

## If something is wrong

The upload renders every kind of page with sample data.
If one fails, nothing changes on your blog, and a message names the file and usually the line.
If a file in `assets` is missing, it names a page, although the mistake may be in the layout.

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

- [Your first theme](first-theme.md): a small theme, file by file.
- [Liquid](liquid.md): the language of the templates, with all tags and filters.
- [Templates](templates.md): every template, its data and an example.
- [Data](data.md): the values of a blog, a post, an image and a person.
- [Examples](examples.md): pieces to copy, such as a grid of pictures.
- [Texts](texts.md): words in several languages.
- [Settings](settings.md): colours, choices, switches and images for the studio.
- [Styles](styles.md): the HTML of posts, Tailwind CSS, diagrams and the large view.
- [JavaScript](javascript.md): scripts of your own, with a switch for light and dark.
