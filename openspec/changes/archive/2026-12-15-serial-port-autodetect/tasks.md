# Tasks

## 1. Implementation

- [x] 1.1 `find_serial_port` with by-id preference and fallback — verify: `tests/test_config.py::test_find_serial_port_falls_back_when_missing`
- [x] 1.2 Serial link and doctor resolve the port at every open — verify: `make check`
- [x] 1.3 `make firmware-upload` detects the port and checks access — verify: run on the hardware (owner)
