# Runbook: Mobile app crash on launch

## Symptoms
- Crash immediately on app launch
- Specific OS version (e.g. Android 14)
- Stacktrace mentions missing permission

## Likely causes
- New permission not declared/handled for OS version
- Notification/location permission flow regression
- Incompatible SDK on new OS

## Checks
1. Reproduce on target OS version/device.
2. Read stacktrace for missing permission/API.
3. Confirm manifest/runtime permission handling.
4. Check recent mobile release notes.

## Recommended actions
- Hotfix permission declaration/handling.
- Provide workaround (disable feature / downgrade).
- Add crash monitoring alert.
