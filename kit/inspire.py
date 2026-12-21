"""Draw unrelated starting words, or optionally pair supplied ideas."""
import argparse
import json
import random
import secrets


# Different domains reduce obvious associations without encoding musical recipes.
# Keep draws independent of the brief, prior sessions and the audio engine's RNG.
_DOMAINS = (
    "glacier delta volcano canyon isthmus ravine plateau grotto dune cliff atoll fjord peninsula reef crater marsh",
    "velvet graphite porcelain cork rubber brass wax bamboo granite silk limestone foam amber glass clay denim",
    "otter lynx moth jellyfish beetle pelican hedgehog gull gecko zebra squid camel badger trout cicada tortoise",
    "orchid kelp cactus willow acorn fern poppy moss thistle tulip ivy birch clover cedar bramble dandelion",
    "custard pretzel ginger mustard pickle saffron dumpling olive caramel radish waffle pepper lentil sorbet plum garlic",
    "zipper sandal mitten sleeve buckle scarf bonnet collar pocket glove apron shoelace helmet button slipper veil",
    "attic archway basement chimney courtyard dome gate pillar staircase balcony corridor cellar chapel lobby driveway skylight",
    "wrench clamp lathe pulley pliers drill valve hinge nail chisel lever anvil spring piston cogwheel ladder",
    "receipt treaty ransom ballot census invoice permit contract passport rumor verdict auction truce tax pardon oath",
    "comet nebula eclipse quasar orbit solstice galaxy meteor asteroid satellite sunrise equinox planet twilight gravity zodiac",
    "sneeze knuckle eyebrow breath scar eyelid hiccup palm tendon ankle rib wrinkle blush fingerprint elbow yawn",
    "relay referee hurdle trophy whistle sprint teammate penalty tournament rookie timeout stadium goalie marathon medal podium",
    "tugboat runway detour bicycle carriage parachute tunnel tram convoy raft taxi skateboard escalator ferry caravan scooter",
    "margin comma footnote chapter headline typo paragraph signature caption riddle glossary alphabet diary fable epitaph prologue",
    "fraction tangent theorem symmetry prism spiral vertex knot cube hexagon proof sum infinity decimal sphere angle",
    "compass microscope capacitor magnet battery antenna radar cable laser lens thermostat diode sensor telescope socket circuit",
    "pillow curtain kettle rug mirror drawer basket vase broom faucet sofa cushion blanket hanger towel teapot",
    "jealousy awe relief doubt patience nostalgia curiosity delight courage envy shame tenderness gratitude fear mischief pride",
    "drought thunder rainbow fog sleet drizzle frost lightning breeze hail cyclone dew blizzard monsoon humidity cloud",
    "shuffle tilt crumble stretch slip fold tumble drift wobble wander collide shrink bounce sway crawl scatter",
    "pawn domino jigsaw dice chessboard jackpot maze token puzzle joker kite puppet yo-yo marble carousel seesaw",
    "dentist tailor acrobat judge beekeeper courier chef pilot librarian gardener diver painter magician midwife miner plumber",
    "museum bakery orchard circus factory harbor pharmacy zoo market school hospital hotel laundromat bank workshop quarry",
    "fragile crooked hollow stubborn sticky uneven silent shallow blunt transparent restless fuzzy weightless lopsided narrow upside-down",
)
_DOMAINS = tuple(tuple(group.split()) for group in _DOMAINS)


def words(seed=None):
    seed = secrets.token_hex(8) if seed is None else str(seed)
    rng = random.Random(seed)
    return dict(seed=seed, words=[rng.choice(group) for group in rng.sample(_DOMAINS, 3)])


def draw(ideas, seed=None):
    # Duplicated phrases should never make one suggestion more likely.
    unique = {}
    for idea in ideas:
        text = ' '.join(idea.split())
        if text:
            unique.setdefault(text.casefold(), text)
    if len(unique)<3:
        raise ValueError('Supply at least three distinct ideas for a chance pairing')
    seed = secrets.token_hex(8) if seed is None else str(seed)
    # Replaying a draw must not change the music engine's random state.
    first,second = random.Random(seed).sample(list(unique.values()),2)
    return dict(seed=seed, encounter=[first,second])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ideas',nargs='*',help='Leave empty for words. Supply three or more ideas for an optional pairing.')
    parser.add_argument('--seed',help='Replay a previous draw with the same inputs')
    args=parser.parse_args()
    try:
        result = draw(args.ideas, args.seed) if args.ideas else words(args.seed)
        print(json.dumps(result, ensure_ascii=False))
    except ValueError as exc:
        parser.error(str(exc))
