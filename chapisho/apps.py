# SPDX-License-Identifier: AGPL-3.0-or-later
from django.apps import AppConfig
from django.core.checks import register
from django.db.models.signals import post_migrate, pre_migrate
from ithibati.signals import signed_out_everywhere


class ProjectConfig(AppConfig):
    # The package this module lives in, whatever the project is called.
    name = __name__.rpartition(".")[0]

    def ready(self) -> None:
        # Here, since the app registry is not ready when this module loads.
        from chapisho import cache, checks, events, log_config, schedules

        # Here, not in settings: evaluating the settings again would replace the processor list
        # that cached loggers hold.
        log_config.configure()
        log_config.connect()

        register(checks.check_secret_key)
        register(checks.check_account_identity)
        # A deploy check: the test runner sets DEBUG to False and would trip it.
        register(checks.check_site_url, deploy=True)

        pre_migrate.connect(cache.create_cache_tables, sender=self)
        post_migrate.connect(schedules.create_default_schedules, sender=self)
        signed_out_everywhere.connect(events.signed_out_everywhere, dispatch_uid="close-streams")
