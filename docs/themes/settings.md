---
description: Settings of a theme that people change in the studio.
---

# Settings

A theme can offer settings, which appear below the themes under **Settings > Design > Look**.
Offer one where two blogs with your theme may want something different, such as the colour or a logo.

Declare them in `theme.json`:

```json
{
    "name": "my-theme",
    "settings": [
        {"key": "accent", "type": "color", "default": "#0f766e"},
        {
            "key": "corners",
            "type": "choice",
            "choices": ["round", "square"],
            "default": "round"
        },
        {"key": "dates", "type": "switch", "default": true},
        {"key": "logo", "type": "image"}
    ]
}
```

Their names are in `locales`:

```json
{
    "setting_accent": "Accent colour",
    "setting_accent_hint": "For links and buttons.",
    "setting_corners": "Corners",
    "setting_corners_round": "Round",
    "setting_corners_square": "Square",
    "setting_dates": "Show dates",
    "setting_logo": "Logo"
}
```

A text that ends in `_hint` is optional and stands below the field.

Templates get the values as `settings`:

```htmldjango
<body class="{{ settings.corners }}">
{% if settings.logo %}
    <img src="{{ settings.logo.src }}" width="{{ settings.logo.width }}"
         height="{{ settings.logo.height }}" alt="{{ settings.logo.alt }}">
{% endif %}
{% if settings.dates %}{{ entry.date | date }}{% endif %}
```

A template that you insert with `render` gets them only if you pass them.

## Types

| Type | Field in the studio | Value |
| --- | --- | --- |
| `color` | A colour | Such as `#0f766e`, six digits in small letters |
| `choice` | A list | One of `choices` |
| `switch` | A switch | `true` or `false` |
| `image` | An upload for an image | An [image](data.md#image), or nothing |

An image has no default.
All other types need one.

## Colours in CSS

A colour that somebody changed reaches your CSS as three variables:

| Variable | Value |
| --- | --- |
| `--setting-accent` | The colour as chosen |
| `--setting-accent-light` | A tone that is readable on white |
| `--setting-accent-dark` | A tone that is readable on a dark background |

They are missing while the colour is the default, so give that as the fallback:

```css
a {
  color: light-dark(
    var(--setting-accent-light, #0f766e),
    var(--setting-accent-dark, #5eead4)
  );
}
```

Each blog and each theme keeps its own values.
A new version of the theme keeps those that still fit.
