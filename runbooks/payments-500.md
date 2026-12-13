# Runbook: Checkout 500 errors

## Symptoms
- HTTP 500 on checkout
- May affect only one region (e.g. EU)
- Error may mention NullReference in PaymentService

## Likely causes
- Null payment provider config for a region
- Recent deploy changed payment routing
- Missing feature flag / env var for region

## Checks
1. Check PaymentService logs for NullReference and region.
2. Confirm EU payment provider config/keys exist.
3. Check recent deploys to checkout/payment service.
4. Verify feature flags for EU rollout.

## Recommended actions
- Roll back recent payment deploy if correlated.
- Restore missing EU provider config.
- Add null checks and alerting.
- Reply to customer with impact, status, ETA.
