---
description: Roles, invitations, your profile, authors on the blog and passkeys.
---

# Team and profile

## Roles

One account is enough for all blogs, with a role on each.

| Role | What it may do |
| --- | --- |
| Superadmin | Everything on every blog. Also creates and deletes blogs, changes domains, and manages accounts, themes and background tasks |
| Admin | Everything an editor may do. Also changes the settings and the team, except the domains |
| Editor | Writes and publishes every post and page, and checks reactions |
| Author | Writes and publishes their own posts |
| Contributor | Writes drafts of their own and submits them for review |

Superadmins look after the whole installation, so they need no role on a single blog.

## The team of a blog

Only admins can open **Settings > Access > Team**.
It lists everybody with a role on this blog, and the invitations that nobody has used yet.

![The team of a blog with an open invitation](../assets/shots/team-light.webp#only-light)
![The team of a blog with an open invitation](../assets/shots/team-dark.webp#only-dark)

### Invite somebody

1. Press **Invite a person**.
2. Note whom the link is for, and choose a role.
3. Press **Create an invitation**, and send the link to the person.
   Chapisho shows it once, and it works once.

If accounts are named by email address, you enter the address instead, and Chapisho sends the invitation by mail.

An invitation expires after seven days.
You can withdraw it before, as long as nobody has used it.

Somebody new creates an account with the link.
Somebody who already has an account on this installation signs in and joins with it.

### Change a role or remove somebody

Press the name of the person to choose another role.
The button at the end of the row removes them from the team, and their posts stay.
You cannot change your own role or remove yourself.

## Your profile

Open **Your profile** in the menu with your name.
It belongs to you and not to a blog, so you fill it in once.

![A profile with a photo, a name, an address and a sentence](../assets/shots/profile-light.webp#only-light){ width="640" }
![A profile with a photo, a name, an address and a sentence](../assets/shots/profile-dark.webp#only-dark){ width="640" }

Below it are your links, such as to your website or your account on Mastodon.

Without a name, no blog names you.
Your username never appears on a blog.

## Authors on the blog

A blog shows your profile once an admin turns on **Show the author below each post** under **Settings > Design > Look**.
It is off at first.

![The author with a photo, a sentence and links below a post](../assets/shots/author-light.webp#only-light)
![The author with a photo, a sentence and links below a post](../assets/shots/author-dark.webp#only-dark)

- Each post ends with the photo, the name, the sentence and the links of its author.
- The name leads to the page of the author at `/author/<address>/`, with all their posts on this blog and a feed.
  You set the address in your profile.

The photo can also be on the [preview images](look.md#preview-images) of your posts.
That is a setting of its own, **Show the photo of the author** under **Settings > Design > Preview images**.

## Your name on Mastodon

If you have an account on Mastodon, it can do two things for you:

- **Show your name below links to your posts**, whoever shares them.
- **Mark your links to the blog as verified** in your profile there, with a green check.
  This proves that the blog and the account belong together.

Both need a blog that [shows authors](#authors-on-the-blog), and a name in your profile.

### Add your account to your profile

1. Open **Your profile** in the menu with your name.
2. Under **Your links**, press **New link**.
3. Enter your account, such as `@ada@mastodon.social`, and press **Add the link**.
   The address of your page there, such as `https://mastodon.social/@ada`, works too.

Your profile then shows what to enter on Mastodon:

![The links in a profile, and the addresses for Mastodon below them](../assets/shots/profile-mastodon-light.webp#only-light){ width="640" }
![The links in a profile, and the addresses for Mastodon below them](../assets/shots/profile-mastodon-dark.webp#only-dark){ width="640" }

### Your name below links

1. Press **Open the setting on Mastodon**.
2. Enter each domain of the list under **Websites allowed to credit you**, and save.

The list holds the domain of every blog that you write for and that shows authors.

### Verified links

1. Press **Open your profile on Mastodon**.
2. Put each address of the list into an extra field.
   The label is up to you, such as "Blog".
3. Save your profile there.
   Mastodon then visits the page, and marks the field once it finds the link back to your account.

Chapisho adds this link back by itself, and readers do not see it.

The list holds your author page, once you have a public post on the blog.
It also holds the start page of the blog, unless an admin turned off **Authors may verify the blog as their website** under **Settings > Design > Look**.
A blog with a password is not in the list, because Mastodon cannot open it.

## Passkeys

You sign in with a passkey, and there is no password.
Add a second one in the menu with your name, such as for another device.
If you lose all of them, a recovery code lets you in.
