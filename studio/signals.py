"""Remove files from disk when the records that own them are deleted."""

from django.db.models.signals import post_delete
from django.dispatch import receiver

from .models import ImageAsset, MusicTrack, OutputFile, PlatformOutput


def _delete_file(field_file):
    if field_file and field_file.name:
        try:
            field_file.storage.delete(field_file.name)
        except OSError:
            pass


@receiver(post_delete, sender=OutputFile)
def _output_file_deleted(sender, instance, **kwargs):
    _delete_file(instance.file)


@receiver(post_delete, sender=PlatformOutput)
def _platform_output_deleted(sender, instance, **kwargs):
    _delete_file(instance.thumbnail)


@receiver(post_delete, sender=MusicTrack)
def _music_deleted(sender, instance, **kwargs):
    _delete_file(instance.file)


@receiver(post_delete, sender=ImageAsset)
def _image_deleted(sender, instance, **kwargs):
    _delete_file(instance.image)
