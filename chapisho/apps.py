# SPDX-License-Identifier: AGPL-3.0-or-later
from django.apps import AppConfig
from django.core.checks import register
from django.db.models.signals import post_delete, post_migrate, post_save, pre_delete, pre_migrate
from ithibati.signals import invitation_accepted, signed_out_everywhere
from pictures.signals import picture_processed


class ProjectConfig(AppConfig):
    # The package this module lives in, whatever the project is called.
    name = __name__.rpartition(".")[0]

    def ready(self) -> None:
        # Here, since the app registry is not ready when this module loads.
        from chapisho import (
            avatars,
            cache,
            checks,
            events,
            images,
            invitations,
            log_config,
            models,
            page_cache,
            page_files,
            photo,
            schedules,
            site_icon,
            versions,
        )

        # Here, not in settings: evaluating the settings again would replace the processor list
        # that cached loggers hold.
        log_config.configure()
        log_config.connect()

        register(checks.check_secret_key)
        # A deploy check: the test runner sets DEBUG to False and would trip it.
        register(checks.check_site_url, deploy=True)

        pre_migrate.connect(cache.create_cache_tables, sender=self)
        post_migrate.connect(schedules.create_default_schedules, sender=self)
        signed_out_everywhere.connect(events.signed_out_everywhere, dispatch_uid="close-streams")

        invitation_accepted.connect(invitations.give_role)
        # Signals, since the deletion of an account or a site takes memberships along.
        post_save.connect(invitations.withdraw_unauthorized, sender=models.Membership)
        # After the deletion: until then the role still allows its holder to invite.
        post_delete.connect(invitations.withdraw_unauthorized, sender=models.Membership)
        pre_delete.connect(invitations.withdraw_addressed, sender=models.Membership)
        pre_delete.connect(invitations.withdraw_of_site, sender=models.Site)
        pre_delete.connect(invitations.withdraw_of_deleted, sender=models.User)

        file = models.Image._meta.get_field("file")
        picture_processed.connect(images.mark_processed, sender=file)
        post_delete.connect(images.delete_files, sender=models.Image)
        post_delete.connect(site_icon.delete_with_site, sender=models.Site)
        post_delete.connect(avatars.delete_file, sender=models.Avatar)
        post_delete.connect(photo.delete_with_account, sender=models.User)

        shown = (models.Site, models.Domain, models.Link, models.Tag, models.Series)
        shown = (*shown, models.ProfileLink, models.MastodonAccount, models.Membership)
        for model in (*shown, models.Post, models.Page, models.Image, models.User):
            post_save.connect(page_cache.renew, sender=model)
        for model in (*shown, models.Post, models.Page):
            post_delete.connect(page_cache.renew, sender=model)
        # Before the deletion, which takes the author from the posts.
        pre_delete.connect(page_cache.renew, sender=models.User)
        models.pages_outdated.connect(page_files.renew)
        post_delete.connect(page_files.forget, sender=models.Site)

        versions.register()
        for model in (models.Post, models.Page):
            post_delete.connect(versions.delete_with_entry, sender=model)
