# Private Interlanguage source FPM companion (#398)

The source PHP entrypoint is inactive in the repository. It must be copied
outside the installation and document root and started exclusively by an
independently reviewed dedicated FPM pool. A private fixed-route Unix HTTP
gateway is the only FastCGI client. The pool alone supplies a local-only
WD_INTERLANGUAGE_SOURCE_CONFIG environment variable. The descriptor and key
are private canonical files; never pass them in HTTP headers or request data.
No public route, arbitrary script, arbitrary FastCGI parameter or wiki
selection is permitted. Both source and dependent runtime use the same
independently approved pair, live security markers and dedicated transport key.

The source accepts only a bounded POST JSON frame, bootstraps the actual
configured central MediaWiki once for the request, acquires both live pair
leases, authenticates the challenge before observing SQL, and retains the
leases through fastcgi_finish_request. The dependent independently retains
its leases through its own observation and subsequent synchronous handoff.
Source failures are not authenticated absence. The source also refuses if the
central native witness producer is unavailable or disabled in its actual
bootstrapped configuration. This check is not a proof of uninterrupted writer
coverage: withdraw both pair approvals, drain affected writers and readers,
and reset/rebuild the private register through native updates before enabling
a new writer-policy interval. Never reapprove old register rows from an
unreviewed interval.

The integration lab uses a real nginx Unix listener and static two-worker
PHP 8.4 FPM pool as the disposable CI identity. Fixed script and configuration,
no TCP listener, no request headers forwarded, bounded body and timeouts.
Previous pipe negative tests remain. This is not a production installation
recipe or a proof of separate runtime UID/ACL provisioning. Review path
ownership and all parents, same-user access risks, socket permissions,
pool isolation, capacity/queue limits, drain, configuration mutation and
key rotation before any deployment. No HTML/Reading admission or durability
change is made here; compare latency and CPU with native/ordinary caches
before activation.

## Release boundary

This companion can be reviewed and installed with the existing merged gitlinks;
all new replay authorizations remain absent. Do not start the private pool or
publish a socket until the exact Core and Interlanguage dependencies, native
visibility guards and runtime configuration have passed coordinated review.
The deployable entrypoint records fixed failure phases only; the disposable
CI exception-location diagnostics are intentionally not shipped. The test-only
branch remains a separate integration fixture, not a deployment source.
A real private-runtime acceptance and permission review are still required.
