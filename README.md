# Vprobe for Home Assistant

An independent Home Assistant integration for Vortex Vitality's Vprobe plant sensors. It uses the [documented Vplants REST API](https://vortexvitality.uk/smart-home-automation/rest-api/) and creates one Home Assistant device for each probe. It requires Home Assistant 2026.6.3 or later and a Vplants account with at least one linked probe that has uploaded a reading.

<!-- ha-marketplace:exclude-start -->
## Install

[![Open Vprobe in Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=sarmate22&repository=vprobe-home-assistant&category=integration)

**Home Assistant 2026.11 or later** — Open **Settings → Marketplace**, search for **Vprobe**, then select **Install**. If Vprobe doesn’t appear in the catalogue yet, use the button above or select **Add from link** and enter `https://github.com/sarmate22/vprobe-home-assistant`.

**Earlier supported versions with HACS** — Search for **Vprobe** in HACS. If it doesn’t appear, use the button above or open **Custom repositories** and add `https://github.com/sarmate22/vprobe-home-assistant` with category **Integration**. Open **Vprobe**, select **Download**, then restart Home Assistant.

**Manual install** — Copy the `custom_components/vprobe` folder into your Home Assistant configuration folder so it contains `custom_components/vprobe/manifest.json`. Restart Home Assistant.
<!-- ha-marketplace:exclude-end -->

## Set up and manage probes

1. In Vplants, open **Profile → Vprobe API** and get your API key. Find the probe's serial on its label or in Plant Overview. Enter the digits without the leading zeros.
2. In Home Assistant, go to **Settings → Devices & services → Add integration → Vprobe**. Enter the API key, polling interval, plant name and first serial number.
3. Open the **Vprobe** integration and select **Add probe** for every additional plant. Use a probe's menu to rename or remove it.
4. To change the polling interval or API key, open **Reconfigure** from the Vprobe integration entry's menu. The interval applies to every configured probe and accepts whole minutes from 1 to 1,440, with a default of 30 minutes. Leave the key field blank to keep the current key.

Each poll makes one live-data request per probe. A shorter interval checks the cloud more often. The probe itself still uploads on its own schedule, which is shown by **Last reading**. API key validation also makes a live request during setup or when you replace the key. Home Assistant stores the credential in your local integration settings.

## Sensors

Each device has 16 live sensors. They show average soil moisture, moisture at three depths, the active depth count, air temperature, humidity, light, battery voltage, Wi-Fi signal, the reading timestamp, four status indicators and Vplants messages. The message sensor shows English descriptions. Its attributes contain the full descriptions, raw codes and any revision supplied by Vplants. A depth value of zero is preserved because the API provides an active count without identifying which depth reported the value. This integration uses the live endpoint only.

If you are switching from YAML REST sensors, take a backup first. You can install this integration and verify one probe before removing the matching YAML REST blocks. While both are enabled, Home Assistant will have two sets of entities and will poll the same probes twice. Check dashboards and automations for the old REST entity IDs and update them to the new entities as needed.

## Tests

With Python 3.14, install `requirements-test.txt` in a virtual environment and run `python -m pytest`. Tests run Home Assistant Core using synthetic responses from the Vplants API.

## Licence

[MIT](LICENSE)
