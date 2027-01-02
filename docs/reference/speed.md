---
description: How many pages Chapisho, WordPress and Ghost serve per minute, and how we measured it.
---

# Speed

We measured how fast Chapisho, WordPress and Ghost serve the same short post.
All of them ran on the same computer, one after the other.

| System | Response time | Pages per minute | Size of the page |
| --- | --- | --- | --- |
| **Chapisho** | 0.2 ms | 700,000 | 1.4 KB |
| WordPress with WP Super Cache, expert mode | 0.4 ms | 317,000 | 17.9 KB |
| WordPress with WP Super Cache, simple mode | 2.0 ms | 76,000 | 17.9 KB |
| Chapisho without the files | 2.6 ms | 27,000 | 1.6 KB |
| Ghost | 12.1 ms | 7,900 | 6.2 KB |
| WordPress | 37.2 ms | 3,800 | 17.8 KB |

Measured on 2 January 2027 with WordPress 7.2, WP Super Cache 3.1.7, Ghost 6.85.2 and Caddy 2.11.9.

## What the numbers mean

Chapisho renders a page once, after a change.
Caddy then serves the finished and compressed file, without asking Chapisho.
WordPress and Ghost build the page for each request, unless a cache keeps it.

- **Response time** is the median for one visitor at a time.
  It does not include the way through the internet, which usually takes longer.
  Your readers will hardly notice a difference of a few milliseconds.
- **Pages per minute** is the number with 50 connections at the same time.
  It shows how many visitors a small server can take, such as after a link from a popular site.
- **Size of the page** is the compressed HTML without images, fonts and styles.
  It depends on the theme. A smaller page also needs less work, so it is part of the result.

The first row needs Caddy, as in the [recommended installation](../install/recommended.md).
With [another proxy](../install/own-proxy.md#another-proxy), Chapisho answers each request itself.
The row "Chapisho without the files" shows that case.

## How we measured

- Each system served one post with one sentence, in its default theme.
- The same Caddy stood in front of all of them, with HTTPS, compression and an access log.
- Each system had four threads of an AMD Ryzen 7 PRO 5850U, together with its database and Caddy.
  The requests came from four other threads of the same computer.
- We used the official Docker images with their default settings.
- After a warm-up, each number is the median of three runs.
- The expert mode of WP Super Cache did not work behind Caddy by itself.
  We changed its rules for Apache, so that they recognise HTTPS.

You can repeat the measurement with Docker and the [script in our repository](https://github.com/oliverandrich/chapisho/blob/main/benchmarks/speed.py).
Your numbers will differ with another computer, other versions and another theme.
