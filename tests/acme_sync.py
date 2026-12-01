"""A Profile for the Acme Sync, a made-up sync generator with two output groups.

SW1 switches Outputs 1 to 4 and SW2 Outputs 5 and 6 between SD (0) and HD (1). SW3 is the SD
pattern and also the audio. SW4 is the frame rate family, and SW5 to SW8 the HD format.
"""

from itch import Profile, X, alias, field, group


class AcmeSync(Profile):
    outputs_1_4 = field(
        channels=[1, 3, 4, 5, 6, 7, 8],
        values={
            # SD: SW3 picks black or bars, SW4 NTSC or PAL. SD ignores SW5 to SW8.
            "ntsc": [0, 0, 0, X, X, X, X],
            "ntsc_bars": [0, 1, 0, X, X, X, X],
            "pal": [0, 0, 1, X, X, X, X],
            "pal_bars": [0, 1, 1, X, X, X, X],
            "ntsc_black": alias("ntsc"),
            "pal_black": alias("pal"),
            # HD ignores SW3, so it leaves the audio as it is.
            "1080i59.94": [1, X, 0, 0, 0, 0, 0],
            "1080p23.98": [1, X, 0, 0, 0, 1, 0],
            "720p59.94": [1, X, 0, 1, 0, 0, 0],
            "1080i50": [
                [1, X, 1, 0, 0, 0, 0],
                [1, X, 1, 0, 1, 0, 0],
            ],
            "1080psf25": alias("1080i50"),
        },
    )
    outputs_5_6 = outputs_1_4.on(channels=[2, 3, 4, 5, 6, 7, 8])
    outputs = group(outputs_1_4, outputs_5_6)
    audio = field(channels=[3], values={"silent": [0], "tone": [1]})
