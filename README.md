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
- Shutdown and Wake-on-LAN buttons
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
