# Runbook: Password reset emails not arriving

## Symptoms
- Users do not receive reset emails
- No bounce messages reported
- Often starts after template or mail config deploy

## Likely causes
- Email provider API key/credentials rotated or missing
- Template deploy broke sender/subject/body
- Emails going to spam due to SPF/DKIM changes
- Background job/queue delay

## Checks
1. Check mail provider dashboard for sends/bounces.
2. Verify SMTP/API credentials and env vars.
3. Check template rendering errors in logs.
4. Test with a known mailbox and check spam folder.

## Recommended actions
- Revert template/config if recent change.
- Fix credentials and restart mail worker.
- Communicate workaround (manual reset) if urgent.
