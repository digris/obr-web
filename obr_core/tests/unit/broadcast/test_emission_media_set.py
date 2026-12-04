from datetime import UTC, datetime, timedelta

import pytest
from broadcast.models import Emission
from catalog.models.media import Master, Media
from catalog.models.playlist import Playlist, PlaylistMedia
from mixer.backend.django import mixer

T0 = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def s(seconds):
    return timedelta(seconds=seconds)


def make_emission(items):
    # items: (media duration [s], cue_in [ms], cue_out [ms], fade_cross [ms])
    playlist = mixer.blend(Playlist)
    for position, (duration, cue_in, cue_out, fade_cross) in enumerate(items):
        PlaylistMedia.objects.create(
            playlist=playlist,
            media=mixer.blend(Media, duration=s(duration)),
            position=position,
            cue_in=cue_in,
            cue_out=cue_out,
            fade_cross=fade_cross,
        )
    return mixer.blend(
        Emission,
        playlist=playlist,
        time_start=T0,
        time_end=T0 + s(3600),
    )


def times(media_set):
    return [
        ((m["time_start"] - T0).total_seconds(), (m["time_end"] - T0).total_seconds())
        for m in media_set
    ]


@pytest.mark.django_db
class TestEmissionMediaSet:
    def test_default_is_unchanged(self):
        # v1 (liquidsoap): slot = media - cues - own fade_cross, no overlap
        emission = make_emission([(180, 0, 0, 0), (200, 0, 0, 5000), (100, 0, 0, 0)])
        media_set = emission.get_media_set(include_all=True, for_playout=True)
        assert times(media_set) == [(0, 180), (180, 375), (375, 475)]

    def test_with_overlaps(self):
        # B overlaps A by B.fade_cross and plays its full range
        emission = make_emission(
            [(180, 0, 0, 0), (200, 10_000, 10_000, 5000), (100, 0, 0, 2000)],
        )
        media_set = emission.get_media_set(
            include_all=True,
            for_playout=True,
            with_overlaps=True,
        )
        assert times(media_set) == [(0, 180), (175, 355), (353, 453)]
        assert media_set[1]["duration"] == s(180)

    def test_with_overlaps_ignores_first_item_fade_cross(self):
        emission = make_emission([(180, 0, 0, 7000), (200, 0, 0, 5000)])
        media_set = emission.get_media_set(
            include_all=True,
            for_playout=True,
            with_overlaps=True,
        )
        assert times(media_set) == [(0, 180), (175, 375)]

    def test_with_overlaps_clamps_to_previous_item(self):
        emission = make_emission([(20, 0, 0, 0), (200, 0, 0, 30_000)])
        media_set = emission.get_media_set(
            include_all=True,
            for_playout=True,
            with_overlaps=True,
        )
        assert times(media_set) == [(0, 20), (0, 200)]


@pytest.mark.django_db
def test_schedule_v2_view(client):
    emission = make_emission([(180, 0, 0, 0), (200, 0, 0, 5000)])
    media = emission.playlist.playlist_media.get(position=1).media
    mixer.blend(Master, media=media, encoding="mp3")
    response = client.get(
        "/api/v1/playout/schedule-v2/",
        {
            "timeFrom": (T0 - s(60)).isoformat(),
            "timeUntil": (T0 + s(600)).isoformat(),
        },
    )
    assert response.status_code == 200
    items = response.json()["items"]
    assert [i["duration"] for i in items] == [180_000, 200_000]
    assert items[1]["media"]["duration"] == 200_000
    assert items[1]["master"]["encoding"] == "mp3"
    assert items[1]["master"]["path"].endswith("/master.mp3")
    assert items[1]["key"] == f"{emission.uid}-{items[1]['key'].split('-')[1]}"
    assert set(items[1]) == {
        "key",
        "timeStart",
        "timeEnd",
        "cueIn",
        "duration",
        "fadeIn",
        "fadeOut",
        "cueOut",
        "fadeCross",
        "media",
        "master",
        "emission",
        "playlist",
    }


@pytest.mark.django_db
def test_with_overlaps_duration_is_whole_ms():
    # sub-ms media duration: times and duration must stay consistent
    emission = make_emission([(180.0004, 0, 0, 0), (200.0006, 0, 0, 5000)])
    media_set = emission.get_media_set(
        include_all=True,
        for_playout=True,
        with_overlaps=True,
    )
    for m in media_set:
        assert m["duration"] % timedelta(milliseconds=1) == timedelta(0)
        assert m["time_end"] - m["time_start"] == m["duration"]
