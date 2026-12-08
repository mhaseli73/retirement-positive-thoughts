# Prepared video package format

Each `library/videos/video_001.json` file describes one topic and its long video plus related Short.
All narration and scene visual instructions are prepared before the GitHub Actions run.

```json
{
  "id": "finance_001",
  "enabled": true,
  "title": "Example finance topic",
  "theme": "Behavioral finance",
  "topic_angle": "A clear educational angle",
  "style": "problem_solution",
  "thumb_text": "SPENDING TRAP",
  "thumb_highlight": "TRAP",
  "long": {
    "title": "Example long-video title",
    "narration": "Full approved narration...",
    "description": "YouTube description...",
    "tags": ["finance", "money"],
    "target_seconds": 300,
    "scenes": [
      {
        "narration": "The words spoken during this scene...",
        "camera": "zoom_in",
        "visual": {
          "character": "stickman",
          "action": "looking worried at a phone",
          "expression": "worried",
          "background": "home",
          "objects": ["phone", "wallet"],
          "metaphor": "loss"
        }
      }
    ],
    "thumbnail_visual": {
      "character": "stickman",
      "action": "holding a credit card",
      "expression": "shocked",
      "background": "plain",
      "objects": ["credit_card", "shopping_bag"]
    }
  },
  "short": {
    "title": "Example Short title",
    "narration": "Full short narration...",
    "description": "Short description...",
    "tags": ["finance", "shorts"],
    "target_seconds": 60,
    "scenes": [
      {
        "narration": "The words spoken during this scene...",
        "camera": "pan_right",
        "visual": {
          "character": "stickman",
          "action": "putting coins into a piggy bank",
          "expression": "happy",
          "background": "desk",
          "objects": ["coins", "piggy_bank"]
        }
      }
    ]
  }
}
```

Supported object names include: `phone`, `wallet`, `credit_card`, `coin`, `coins`, `cash`, `piggy_bank`,
`shopping_bag`, `house`, `chart`, `bar_chart`, `graph`, `calculator`, `receipt`, `bill`, `document`,
`clock`, `laptop`, `car`, `stairs`, `bank`, `building`, and `office`. Unknown object names are shown as a simple
symbolic block until a specific drawing is added to `local_drawer.py`.

Supported backgrounds: `plain`, `white`, `studio`, `room`, `home`, `office`, `desk`, `store`, `bank`, `street`.
Supported camera moves: `zoom_in`, `zoom_out`, `pan_left`, `pan_right`, `pan_up`, `pan_down`.

The `visual` dictionary is intentionally compact. Add only the objects needed to communicate the scene.
The image renderer creates each composition locally with Pillow; it does not fetch or generate images online.
