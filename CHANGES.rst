Changelog
=========

.. You should *NOT* be adding new change log entries to this file.
   You should create a file in the news directory instead.
   For helpful instructions, please see:
   https://github.com/plone/plone.releaser/blob/master/ADD-A-NEWS-ITEM.rst

.. towncrier release notes start

15.1.4 (2026-12-01)
-------------------

Bug fixes:


- Keep the selected revision when choosing an existing OiRA Tool as the source for a new tool. (#5573)


15.1.3 (2026-11-30)
-------------------

Bug fixes:


- Load Matomo tracking dimensions only on opt-in and fall back to template
  values on non-JSON responses.
  @thet
- Point to the correct changelog file for releases.

  Releases on pypi referenced the wrong, historical changelog file.
  Now it's using the current.


15.1.2 (2026-11-30)
-------------------

Bug fixes:


- Matomo: Avoid a JSON parse error with empty responses from @@piwikvars.json. @thet (#5293)
- Remove obsolete module and risk behavior registrations from new and existing sites.
  @ale-rt
- Remove some deprecation warnings.
  @ale-rt


15.1.1 (2026-11-25)
-------------------

Bug fixes:


- Matomo: Emit debug messages instead of errors when Piwik variables loadings fails. @thet (#5293)


15.1.0 (2026-11-25)
-------------------

New features:


- Matomo: Move integration script to own resource.
  This will reduce the payload per page view, as the script can be cached by the
  browser. Also, browsers won't report "unsafe-inline" CSP error. (#5293)


Bug fixes:


- Matomo: Preserve page context while loading tracking dimensions.
  Register navigation tracking before the initial dimensions request and snapshot
  page metadata before fetching.
  Track page views in navigation order, even if the dimensions requests complete
  out of order, and use the previous page as referrer for in-page navigations.
  Retain legacy reporting values. (#5293)
- Respect the `euphorie.personal_details__enabled` registry record.
  @ale-rt (#5429)


15.0.0 (2026-11-09)
-------------------

Breaking changes:


- Support Plone 6.2 and SQLAlchemy 2.1.
  @ale-rt (#5421)


Internal:


- Apply plone.meta.
  @ale-rt
