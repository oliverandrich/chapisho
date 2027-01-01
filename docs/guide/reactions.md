---
description: Connecting Mastodon, sharing posts, replies, webmentions and blocking.
---

# Reactions and Mastodon

![Two replies from Mastodon below a post](../assets/shots/reactions-light.webp#only-light)
![Two replies from Mastodon below a post](../assets/shots/reactions-dark.webp#only-dark)

Chapisho has no comment form.
It shows what people reply on Mastodon, and links from other blogs that send webmentions.

## Connect Mastodon

1. Open **Settings > Networks > Mastodon**, and enter your server, such as `mastodon.social`.
2. Your server asks whether Chapisho may read and write posts.
   Allow it, and it leads you back.

A blog has one account, and each blog can have its own.

## Share a post

Once an account is connected, new posts are shared when you publish them.
**Share on Mastodon** in the details turns this off for one post, and **Share new posts** under **Settings > Networks > Mastodon** for all new ones.
A preview shows the text, and **Change the text** replaces it with your own.

| Kind | What appears on Mastodon |
| --- | --- |
| Article | Title, excerpt and a link |
| Note | The text with up to four images |
| Photo | The text with up to four images and a link |
| Link | Your comment and the link to the other page |

A text over 500 characters is cut, with a link to the blog.

- A planned post is shared when it appears.
- Posts from before the connection are shared only if you turn it on in their details.
- **Update** also changes the post on Mastodon.
- **Unpublish** deletes it there, together with its likes and replies.
- Posts that are readable only with the link are never shared, and neither are pages or posts of a blog with a password.

## Approve reactions

New reactions are on the page **Reactions**, and the sidebar counts those that wait.
The first reply of a person waits for your approval; later ones appear immediately.
For webmentions this holds for the site.
Likes and shares from Mastodon count immediately, as numbers without names.
Private replies never appear.

New replies arrive within five minutes.
If somebody edits or deletes a reply, the blog follows later; for older posts this can take days.

| Action | What happens |
| --- | --- |
| Approve | The reaction appears, and so do later ones from there |
| Answer | Sends your answer from the account of the blog, and approves the reply |
| Hide | The blog does not show the reaction |
| Delete | A reply from Mastodon does not come back. Another blog may send its webmention again. |
| Block | Deletes everything from this person or site and refuses new reactions |

Answers that you write in another app appear on the blog too, if they are public.
Deleting an answer of your own in the studio also deletes it on Mastodon.

## Webmentions

When you link another blog, Chapisho tells it, if that blog accepts webmentions.
You need no setting for that.

## Your name below shared links

Mastodon can name an account below links to your blog.
That is the author of the post, if the blog shows authors and their profile links to Mastodon, or else the account of the blog.
The account has to allow your domain first; the page **Mastodon** shows the domain and leads to the setting.
