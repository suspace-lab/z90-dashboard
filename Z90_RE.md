# Z90 Reverse Engineering Notes

## Current Conclusion

352 Z90 is not using the old X83/X50 local UDP protocol from `ha-352-airpurifier`.
The official app uses 352 cloud login plus Aliyun IoT APIs.

The old HA integration can reach neither useful local UDP data nor the Z90 cloud model.

## Evidence

- PCAP has no traffic to `192.168.50.112` and no UDP `11530`.
- App traffic goes to:
  - `app.352air.com`
  - `api.link.aliyun.com`
  - `public.iot-as-mqtt.cn-shanghai.aliyuncs.com`
- MQTT/API traffic is TLS, so normal PCAP cannot reveal payloads.
- APK decompile shows Z90 is handled by Aliyun IoT property APIs.

## Z90 Identifiers

- Product enum: `DeviceConstant.Device.Air_Z90`
- Product key: `a1o2ZnhLc0x`
- Main displayed properties:
  - `PM25`
  - `HCHO`
  - `powerstate` for newer air devices in update payloads
  - `PowerSwitch` also exists in the common air property model

The app calls:

- `/uc/listBindingByAccount`, API version `1.0.2`
- `/thing/info/get`, API version `1.0.2`
- `/thing/properties/get`, API version `1.0.2`
- `/thing/properties/set`, API version `1.0.2`
- `/thing/service/invoke`, API version `1.0.2`

These requests use Aliyun `iotAuth`.

## 352 Login

352 API host:

```text
https://app.352air.com
```

Login endpoint:

```text
POST /api/v1/enduser/login
```

Required headers found in APK:

```text
Authorization: Token <access_token or empty before login>
ts: <unix seconds>
sign: md5(APPID + path + ts)
```

`APPID`:

```text
8d5018f2bc0f11ea8e6388e9fe5ac5b6
```

The helper script `tools/z90-352-login.py` validates this part.

## Current Working Read Path

HTTPS interception confirmed that the 352 app calls:

```text
GET /api/device/info/<iot_id>
```

This 352 endpoint returns the Z90 current property snapshot directly. It does
not require reproducing Aliyun CloudAPI request signing, only a valid 352
`access_token`.

Use:

```bash
Z90_352_ACCOUNT='...' Z90_352_PASSWORD='...' ./tools/z90-read.py
```

or:

```bash
Z90_352_TOKEN='...' ./tools/z90-read.py
```

Confirmed fields include:

- `PM25`
- `PM10`
- `HCHO`
- `TVOC`
- `CurrentTemperature`
- `RelativeHumidity`
- `PowerSwitch`
- `WindValue`
- `WindSpeed`
- `WorkMode`
- `WiFI_RSSI`
- `FilterLifeTimePercent_1`
- `FilterLifeTimePercent_2`
- `FilterLifeTimePercent_3`
- `HardwareFirmwareVersion`

## Aliyun API Notes

The 352 `access_token` is not enough to call `/thing/properties/get` directly.
The app passes it into:

```text
LoginBusiness.authCodeLogin(access_token)
```

Then Aliyun SDK creates `IoTCredentialData` containing:

- `iotToken`
- `refreshToken`
- `identity`

The SDK injects `iotToken` into `iotAuth` API requests. HTTPS interception
confirmed `/thing/properties/get` also returns the same live properties, but
direct replay fails with HTTP 403 because `x-ca-signature` is bound to the
CloudAPI signing flow. For the local dashboard path, the 352 `/api/device/info`
endpoint is the simpler read-only source.

## Observed Z90 Control Properties

After exercising the Z90 controls in the 352 app, HTTPS capture shows that
interactive control uses Aliyun property set APIs:

```text
POST /living/thing/properties/set
POST /thing/properties/set
```

No successful `thing/service/invoke` call was observed during this pass.

The captured property writes were:

| Property | Observed values | Likely app control |
| --- | --- | --- |
| `WorkMode` | `0..5` (TSL; captures observed `1`, `2`) | standby, auto, sleep, Skin, manual, drying |
| `WindSpeed` | `0..6` | fan speed level |
| `WindValue` | `0..2000` | current airflow in m3/h |
| `illumination` | `0`, `1` | display/light toggle |
| `StandbySensorSwitch` | `0`, `1` | standby sensor toggle |
| `SmartModeSwitch` | `0`, `1` | smart mode toggle |
| `PCISwitch` | `0`, `1` | PCI/ion function toggle |
| `UVLEDSwitch` | `0`, `1` | UV LED toggle |
| `MicrowaveSensor` | `1` | motion/radar sensor setting, included in bundled settings writes |
| `PM25ThresholdOn` | `35` | PM2.5 on threshold |
| `PM25ThresholdOff` | `5` | PM2.5 off threshold |
| `HCHOThresholdOn` | `80` | HCHO on threshold |
| `HCHOThresholdOff` | `30` | HCHO off threshold |
| `TVOCThresholdOn` | `600` | TVOC on threshold |
| `TVOCThresholdOff` | `300` | TVOC off threshold |
| `SetResearchAll` | `1` | force/trigger all-property refresh |
| `ResearchAllProperty` | `android`, `update` | force/trigger all-property refresh |
| `WiFI_RSSI` | `10` | app/device diagnostic write observed once |

The app often follows a real control write with `SetResearchAll=1` or
`ResearchAllProperty=update`, then reads `/thing/properties/get` and
`/api/device/info/<iot_id>` again.

Timer list reads use:

```text
POST /scene/timing/list/get
```

The captured responses had `total: 0` and `scenes: []`. No timer create,
update, or delete call was observed in this pass.

## Python Reimplementation Status

Implemented in `tools/z90_api.py` and `tools/z90.py`:

- 352 login signing
- 352 `/api/device/info/<iot_id>` read
- 352 history endpoints for PM2.5, PM10, HCHO, TVOC, temperature/humidity, outdoor PM2.5
- Aliyun CloudAPI HmacSHA1 signature generation
- Aliyun `/thing/properties/get`
- Aliyun `/thing/status/get`
- Aliyun `/scene/timing/list/get`
- Aliyun `/living/thing/properties/set`
- Aliyun `/thing/properties/set`
- Aliyun `/thing/service/invoke`
- Aliyun `/account/checkOrRefreshSession`
- Aliyun OpenAccount `/api/prd/loginbyoauth.json`
- CLI wrappers for power, auto/manual/mode, wind speed, screen, smart mode, standby sensor, PCI, UV, child lock, voice, smart thresholds, and raw property writes
- local cache persistence for 352 tokens, OpenAccount `sid`, and Aliyun `iotToken`/`refreshToken`/`identityId`
- automatic cached `iotToken` refresh before control calls when a cached Aliyun refresh session exists

Important implementation notes:

- The CloudAPI signature is fully reproduced.
- `fySecret` from the APK is sufficient for `api.link.aliyun.com` CloudAPI requests.
- Fresh `iotToken` acquisition is now implemented through the Aliyun OpenAccount session step:
  `352 access_token -> OpenAccount loginbyoauth -> sid -> /account/createSessionByAuthCode -> iotToken`.
- Directly passing the 352 `access_token` or `air_token` to
  `/account/createSessionByAuthCode` returns `26101 会话 Id 不存在`.
- The OpenAccount request is
  `POST https://living-account.cn-shanghai.aliyuncs.com/api/prd/loginbyoauth.json`
  with form field `loginByOauthRequest=<json>`. The JSON contains
  `authCode=<352 access_token>`, `oauthPlateform=23`, `oauthAppKey=27554844`,
  and risk-control fields.
- The earlier signature mismatch was caused by an incomplete canonical resource.
  OpenAccount CloudAPI signing includes form parameters in the resource string,
  sorted by key, without URL escaping. With that rule, captured
  `loginbyoauth` signatures match the APK `fySecret` HMACSHA1 path.
- Captured old Aliyun credentials can expire or be invalidated. In the current
  local mitmweb capture, the old `iotToken` returned 401 and
  `/account/checkOrRefreshSession` returned `2401 refreshToken invalid`.
- Control commands can execute from only 352 account credentials/cache. No App,
  Frida, patched APK, Android emulator, or local signing service is required.
