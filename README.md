<p align="center"><img src="custom_components/lekker/brand/icon.png" width="96" alt=""></p>

# Lekker for Home Assistant

Brings your household's meals, shopping lists and freezer from [Lekker](https://github.com/joeShuff/Lekker) into Home Assistant.
Changes show up as they happen, in both directions.

## What you get

For each household:

| Entity | What it shows |
| --- | --- |
| `calendar.…_meal_plan` | Every planned meal as an all-day event, with servings, note and a link to the recipe |
| `sensor.…_dinner_today`, `sensor.…_dinner_tomorrow` | What's for dinner. `unknown` when nothing is planned |
| `image.…_dinner_today`, `image.…_dinner_tomorrow` | The recipe's photo, or a placeholder |
| `todo.…` | One for each shopping list. Add, change, tick off and remove items |
| `binary_sensor.…_defrost_for_tomorrow` | On when a meal planned for tomorrow is still in the freezer |
| `sensor.…_freezer_portions` | Portions in the freezer |
| `sensor.…_urgent_shopping` | Urgent items still to buy |

On a shopping list, an item's description is its amount on the first line, then its note. Names are read like in Lekker, so
adding "2 l milk" adds milk with an amount of 2 l. Ticking something off here doesn't teach Lekker your route round the shop.

The **Plan a meal** action (`lekker.plan_meal`) adds a recipe by name, or any other text, to a day.

## Installing

You need Home Assistant 2026.10 or later, and a version of Lekker that includes
[API keys for the whole API](https://github.com/joeShuff/Lekker/pull/59).

1. In HACS, open the menu, choose **Custom repositories** and add `https://github.com/joeShuff/lekker-homeassistant` as an **Integration**.
2. Download Lekker and restart Home Assistant.
3. In Lekker, switch to the household you want, then go to **Household → API keys** and make a key.
4. In Home Assistant, go to **Settings → Devices & services → Add integration → Lekker**, and enter Lekker's address and the key.

A key belongs to one household, so repeat steps 3 and 4 for each one.

## Examples

A reminder with a photo:

```yaml
actions:
  - action: notify.all_devices
    data:
      title: Meal reminder
      message: "Tonight's dinner is {{ states('sensor.lekker_home_dinner_today') }}"
      data:
        image: /api/image_proxy/image.lekker_home_dinner_today
```

Plan a meal:

```yaml
actions:
  - action: lekker.plan_meal
    data:
      meal: Spaghetti bolognese
      date: "{{ (now() + timedelta(days=1)).date() }}"
```

## Developing

```sh
python3.14 -m venv .venv && .venv/bin/pip install -r requirements_test.txt
.venv/bin/pytest
```

### Releasing

Run [**Release**](https://github.com/joeShuff/lekker-homeassistant/actions/workflows/release.yml) and choose which part of the version to
raise. It tests `main`, raises the version in `manifest.json` and publishes a GitHub release listing the merged pull requests. Home Assistant
then offers the update. If the version in `manifest.json` isn't released yet, that one is released instead.
