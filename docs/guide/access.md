---
description: Posts that only a link reaches, passwords for a post or a blog, and AI bots.
---

# Who can read

A blog is open to everybody at first.
You can limit that for a single post or for the whole blog:

| Choice | Who can read | Where to set it |
| --- | --- | --- |
| Everyone | Everybody | The default |
| [Only with the link](#only-with-the-link) | Everybody who has the link of the post | In the details of the post |
| [Link and password](#a-password-for-a-post) | Everybody who has the link and the password of the post | In the details of the post |
| [Password for the blog](#a-password-for-the-whole-blog) | Everybody who has the password of the blog | **Settings > Access > Password** |

Nobody needs an account to read.
To show somebody a draft, send them the link of the [preview](writing.md).
It works for a week, also on a blog with a password.

## Only with the link

Open **Visibility & password** in the details of a post, and choose **Only with the link**.
It applies once you press **Publish** or **Update**.

![The choice who can read a post, with a field for a password](../assets/shots/visibility-light.webp#only-light){ width="383" }
![The choice who can read a post, with a field for a password](../assets/shots/visibility-dark.webp#only-dark){ width="383" }

The post is then in no list, feed or search, and search engines are asked to leave it out.
**Copy the link** is at the top of the details.

The address differs from the public one.
If you make a public post unlisted, its former address stops working.

Pages do not have this choice, and contributors do not see it, since others publish their posts.

## A password for a post

A post that is readable only with the link can also have a password.
Enter it below the choice, and press **Publish** or **Update**.
To remove it later, tick **Remove the password** in the same place.

Readers see a form that shows neither the title nor a preview.
The address can contain the title, so change it if the title says too much.

## A password for the whole blog

Only admins can set it, under **Settings > Access > Password**.

![The setting for the password of a blog](../assets/shots/settings-password-light.webp#only-light)
![The setting for the password of a blog](../assets/shots/settings-password-dark.webp#only-dark)

Readers see the name of the blog and a field for the password:

![The form that asks for the password of a blog](../assets/shots/password-form-light.webp#only-light)
![The form that asks for the password of a blog](../assets/shots/password-form-dark.webp#only-dark)

With a password, the blog has no feeds, no previews for shared links and no webmentions.
It shares no posts on Mastodon either.
Posts that are readable only with the link stay open for those who have it.

## What to know about passwords

- Chapisho stores no password that somebody could look up, so note it down.
- A browser remembers the password for 30 days.
  After a new password, everybody has to enter that one.
- After five wrong attempts, an IP address has to wait until the next full hour.
- Images have addresses of their own.
  Somebody who knows the address of an image can open it without a password.

## AI bots

Companies that build AI send programs through the web, which read pages like yours.
Each blog decides what they get.
Only admins can choose, under **Settings > Access > AI bots**.

![The three choices for AI bots](../assets/shots/settings-ai-bots-light.webp#only-light)
![The three choices for AI bots](../assets/shots/settings-ai-bots-dark.webp#only-dark)

| Choice | What bots get |
| --- | --- |
| Ignore | The same pages as everybody else. This is the default. |
| Block | Nothing. This applies to bots that train AI models, feed AI search engines or fetch pages for assistants. |
| Support | Your texts as Markdown, which they read more easily. `/llms.txt` lists them. |

With **Block**, you can still let assistants read a page when somebody asks them to, such as when somebody gives ChatGPT a link to your blog.

Chapisho recognises a bot by the name that it sends.
A bot that hides what it is gets through.
Programs that use a browser on behalf of a person count as readers.

### What this does not do

**Block** turns away bots that say who they are, and readers notice nothing of it.
It does not find bots that pretend to be a browser, and it is no protection against a flood of requests.

Tools such as [Anubis](https://github.com/TecharoHQ/anubis) are made for that.
Anubis runs as a program of its own in front of a website, and gives each browser a small task to compute before it shows the page.
This also stops many bots that hide, but readers wait for a moment, and useful bots such as the Internet Archive may be kept out.

Most blogs do not need it.
Chapisho does not include Anubis, and we have not tested the two together.
