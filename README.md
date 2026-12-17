# ReadyNAS Local Integration for Home Assistant

![HA Integration](https://img.shields.io/badge/Home%20Assistant-Custom%20Component-blue)

A Home Assistant custom integration for NETGEAR ReadyNAS devices. Control and monitor your NAS directly through Home Assistant.
## Compatibility

- You must have ReadyNAS OS v9.6.3 or newer.
- It has only been tested on ReadyNAS 104 & ReadyNAS Ultra 2 so far.
  
## Features

- Monitor disk status and temperature
- Track volume health and usage
- View system information (CPU temperature, fan speed)
- State-aware Power switch, plus separate Shutdown and Wake-on-LAN buttons
- Real-time status updates
- SSL support with verification options

## Installation

### **HACS Installation**

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=jasonwragg&repository=home-assistant-readynaslocal&category=integration)

1. Open **HACS** in Home Assistant.
2. Go to **Integrations** → Click **+**.
3. Add this repository: `https://github.com/jasonwragg/home-assistant-readynaslocal`
4. Install and restart Home Assistant.

### **Manual Installation**
1. Copy the `readynaslocal` folder to your Home Assistant `custom_components/` directory.
2. Restart Home Assistant.
3. Go to **Settings** → **Devices & Services** → Add `ReadyNAS Local`.

### Configuration

The integration needs the following information:
- Host: IP address or hostname of your ReadyNAS
- Username: Admin username for the ReadyNAS
- Password: Admin password
- SSL Options: Enable/disable SSL verification

## Dashboard card

The bundled ReadyNAS card combines native Home Assistant tiles, a storage gauge
and a free-space statistics graph. It requires no separate HACS frontend
installation or Decluttering Card. The card discovers entities by integration
registry identity and selected device, so renaming entities does not break it.
It uses existing HA states and statistics; it does not issue requests to the NAS.

After updating the integration, restart Home Assistant and reload the browser.
In a dashboard's **Add card** dialog, search for **ReadyNAS**, select your device
and adjust the visual configuration. A full-width card is the default in Sections
views. Storage-mode Lovelace resources are registered automatically. For YAML
resource mode (or if automatic registration fails), add the module manually:

```yaml
lovelace:
  resource_mode: yaml
  resources:
    - url: /readynaslocal/readynas-card.js?v=1
      type: module
```

In storage mode the same URL can be added under Settings → Dashboards →
Resources (enable Advanced Mode in your profile if necessary). Do not add a
second resource if it is already registered. Use a current Home Assistant
frontend with native card helpers and form-editor support; older frontend
versions may require editing the card configuration in YAML.

Minimal card configuration:

```yaml
type: custom:readynas-card
device_id: YOUR_DEVICE_REGISTRY_ID
```

The editor can set the following options (all are optional):

```yaml
name: ReadyNAS-1
volume: data
show_heading: true
show_power: true
show_health: true
show_system: true
show_storage: true
show_history: true
confirm_shutdown: true
warning_threshold: 80
critical_threshold: 95
days_to_show: 90
```

If volume is omitted, the card prefers the volume named `data`, then the first
discovered volume in alphabetical order. Enter another exact volume name for
multi-volume systems. Disabled entities are omitted; newly discovered entities
appear as the HA registry updates. Existing offline entities remain visible
with their native unavailable state, and the history graph remains accessible.
The power icon uses explicit wake/shutdown actions; only shutdown prompts for
confirmation by default. Tapping the tile body opens more-info, just like other
HA tiles. The confirmation is a dashboard safeguard, not a restriction on
service calls or other cards.

If all ReadyNAS entries are removed or the integration is uninstalled, remove
the ReadyNAS card resource from the dashboard resource list if no longer needed.

## Entities Created

### Sensors
- CPU Temperature
- Fan Speed
- Disk Status (for each disk)
  - Temperature
  - Status
  - Model information
- Volume Information
  - Health status
  - Capacity
  - Usage statistics
  - RAID configuration

### Storage accounting

Volume capacity, free space and used space use stable decimal GB (1 GB =
1,000,000,000 bytes). The ReadyNAS capacity and free fields are interpreted as
KiB, consistent with the existing parser. Home Assistant can display a
different unit using its standard entity unit settings. Used space is capacity
minus free space, and utilisation is used space divided by capacity times 100.
The separately reported DataUsedKB is exposed as the volume's
`data_used_gb` diagnostic attribute; it can differ from total occupied space
because of snapshots, metadata and other filesystem accounting.

Missing, negative, non-finite or contradictory size readings do not produce a
fabricated utilisation value. A zero-capacity volume has unknown utilisation.
The existing low-space binary sensor still monitors the first volume and
triggers above 90%, using the corrected percentage.

When updating from older versions, entity IDs remain unchanged, but recorded
historical values are not rewritten. Graphs may show a step where the corrected
units and calculation begin.

### Power switch

Power is the primary device control. Standard Home Assistant switch actions
turn on, turn off and toggle are supported. Turning on sends Wake-on-LAN;
turning off requests a graceful shutdown. Existing button entity IDs are
unchanged; Shutdown uses the power-off icon.

Power shows on when the NAS responds to the API or an ICMP ping. When the API
cannot be reached, one bounded ping is attempted per existing polling cycle,
including during API backoff. This allows the switch to show on while the NAS
is still booting. Shutdown is not available until the API snapshot succeeds.
Healthy polling does not send additional pings.

Off is inferred only after at least two missed pings spanning at least 60
seconds following an actual API connection failure. Short interruptions retain
the last observed state. DNS, permission, authentication and protocol failures
without positive reachability evidence yield unknown, not off. ICMP-filtered
networks can make the inferred state inaccurate; reachability is not a
physical power measurement. The switch is available when a MAC address is
cached or the NAS is observed on. Commands do not optimistically change state.

### Buttons
- Shutdown: Safely power off your ReadyNAS (available while online)
- Wake on LAN: Send a magic packet to each discovered network interface

#### Wake-on-LAN

Enable Wake-on-LAN on your ReadyNAS (if supported by its model and firmware).
The NAS must remain connected to mains power and the wired network after shutdown.
Home Assistant and the NAS should be on the same broadcast network. The integration
uses Home Assistant's built-in `wake_on_lan.send_magic_packet` action with its default
broadcast address and UDP port 9; no separate Wake-on-LAN setup is needed.

Existing installations must successfully contact each NAS at least once after updating
so its MAC addresses can be cached. New entries learn the addresses during setup.
The button is unavailable until at least one valid MAC is known. Addresses are retained
across reloads and Home Assistant restarts, and missing MAC responses do not clear them.
For a NAS with several interfaces, one packet is sent to each unique valid unicast MAC.
The button remains available while the NAS is offline, and pressing it sends a request
rather than confirming that the NAS has started. The polling coordinator will restore
monitoring once the NAS responds. No packets are sent automatically at startup.

## Support

Please [open an issue](https://github.com/jasonwragg/home-assistant-readynaslocal/issues/new) for support.

## Contributing

1. Fork the repository
2. Create your feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add some amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## Disclaimer

This integration is not affiliated with or endorsed by NETGEAR.
