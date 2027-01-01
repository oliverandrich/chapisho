---
description: Name, icon, themes, colours, the start page, menus and preview images.
---

# Look and menus

Only admins can change these settings.

| Page in the sidebar | What you change there |
| --- | --- |
| **Settings > Blog > General** | Icon, name, description, copyright, language and time zone |
| **Settings > Design > Look** | Start page, theme and colours, and what appears with a post |
| **Settings > Design > Menus** | The links at the top and bottom, and your profiles elsewhere |
| **Settings > Design > Preview images** | The image that other sites show with a shared link |

## General

![The page General with the icon, the name, the description, the copyright, the language and the time zone of a blog](../assets/shots/settings-site-light.webp#only-light)
![The page General with the icon, the name, the description, the copyright, the language and the time zone of a blog](../assets/shots/settings-site-dark.webp#only-dark)

| Setting | What it does |
| --- | --- |
| Icon | Appears in the browser tab, on the home screen of phones and in feed readers. A square of 512 pixels or more is best. |
| Name | Stands at the top of the blog and in the title of its feed |
| Description | Stands above the latest posts, and search engines can show it. It can have bold words and links. |
| Copyright | Stands after the © at the end of each page, such as `2019–2027 Ada Lovelace`. If empty, the name of the blog stands there. |
| Language | Sets the words of the theme, the form of dates and the rules of the search |
| Time zone | Counts for the dates on the blog and for planned posts |

The language is that of your readers.
The studio follows the language of your browser.

### Delete a blog

Superadmins see **Delete the site** at the end of this page.
Chapisho asks for the name of the blog and then removes it with all posts, pages and images, for good.

## Look

![The page Look with the start page, four themes and the accent colour of the active one](../assets/shots/settings-look-light.webp#only-light)
![The page Look with the start page, four themes and the accent colour of the active one](../assets/shots/settings-look-dark.webp#only-dark)

### Start page

A blog starts with the latest posts.
Choose one of your published pages to start with that instead.
The posts are at `/blog/` then.

The blog does not show the title of the start page.
Write a heading into the text if you want one.

### Themes

A theme sets the fonts, colours and layout of the blog.
Texts and images stay as they are when you switch.
Press **Preview** to see your blog in a theme before readers do, and **Use** to switch to it.

This is a blog in the default theme:

![A blog in the default theme](../assets/shots/blog-light.webp#only-light)
![A blog in the default theme](../assets/shots/blog-dark.webp#only-dark)

The theme **Microblog** is a narrow column for short posts.
Notes, photos and links appear in full, and an article with its title and first words:

![A blog in the theme Microblog](../assets/shots/microblog-light.webp#only-light)
![A blog in the theme Microblog](../assets/shots/microblog-dark.webp#only-dark)

The theme **Photos** starts with a grid of pictures.
A post without a picture shows its title or first words there.
The page of a photo has the text and the replies beside the picture:

![A blog in the theme Photos](../assets/shots/photos-theme-light.webp#only-light)
![A blog in the theme Photos](../assets/shots/photos-theme-dark.webp#only-dark)

The fourth one, **Plain**, has a serif font and blue links.

### Settings of the theme

A theme can have settings of its own, which appear below the list.
Default, Microblog and Photos have one for their accent colour, such as that of links.
Where this colour would be hard to read, the blog makes it darker or lighter.

**Preview** beside **Save the settings** shows your choice before you save it.
**Back to the defaults** returns to the values of the theme.
Each theme keeps its own settings, also while you use another one.

### Your own theme

The icon :lucide-download: downloads a theme as a ZIP file.
Change it and upload it again with **Upload a theme**.
An uploaded theme belongs to this blog alone.
If you upload a new version of the theme in use, it waits until you press **Take over**.
[Your own theme](../themes/index.md) describes how to write one.

### Covers, authors and frames

Three more sections stand below the theme:

| Section | What you turn on or off |
| --- | --- |
| Cover images | A large image above the title of articles and pages. See [Cover images](images.md#cover-images). |
| Authors | The name, photo and links of the author below each post. See [Authors on the blog](team.md#authors-on-the-blog). |
| Embedded content | Whether content of other sites waits for a click. See [Frames wait for a click](embeds.md#frames-wait-for-a-click). |

## Menus

![The page Menus with four links in the main menu, one in the footer and two for social media](../assets/shots/settings-menu-light.webp#only-light)
![The page Menus with four links in the main menu, one in the footer and two for social media](../assets/shots/settings-menu-dark.webp#only-dark)

There are three lists of links:

- **Main menu**, at the top of every page
- **Footer**, at the bottom, such as for the imprint
- **Social media**, shown as icons

Press **New link** below a list to add one.
The arrows change the order.
To change a link, remove it and add it again.

### Main menu and footer

A link leads to one of your pages, to the latest posts, the archive, the photos or the search, or to any other address.
Without a text of your own, the link has the title of the page.
A link to a page appears only while readers can open that page.

### Social media

Enter the address of your profile, or its name such as `@robin@social.example`.
Chapisho recognises most services by the address and shows their icon.
If the wrong one appears, choose the service yourself.

## Preview images

Other sites, such as Mastodon, show an image with a shared link.
Chapisho takes the first image of the post with at least 600 x 315 pixels.
Without one, it draws a card with the title.

![The page Preview images with a drawn card, four styles, eight colours and two more options](../assets/shots/settings-card-light.webp#only-light)
![The page Preview images with a drawn card, four styles, eight colours and two more options](../assets/shots/settings-card-dark.webp#only-dark)

The page sets how these cards look, and shows an example right away:

- **Style:** lines, a gradient, shapes or an image of your own behind the title.
  Each post gets its own pattern, unless you chose an image.
- **Colour:** one of eight for the patterns.
- The name of the blog above the title, and the photo of the author in a corner.

For a single post, the section **When shared** in its [details](publishing.md#the-details) offers another image and other texts.
