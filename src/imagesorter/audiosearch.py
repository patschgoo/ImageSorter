"""Searching what is said (transcript lines) and what can be heard (sound vectors).

- Said: the search words are looked up in the transcript lines. A line (with
  the next one, as Whisper may split a sentence) counts when it holds nearly
  all the words; the video opens where it was said.
- Heard: the search text, read as "the sound of ...", is compared with every
  10 seconds of sound (CLAP). A clip counts when it scores above HEARD and
  fits the text better than any of a list of everyday sounds that mean
  something else. This keeps "receipt" or "sunset" from finding random videos.
  Only searches that name something that makes a sound are compared at all:
  CLAP reads names like "Owen" or "Hamburg" as "someone speaking" and would
  find every video with speech.
"""

from __future__ import annotations

import re
import sqlite3
import threading
import unicodedata
from dataclasses import dataclass

import numpy as np

from imagesorter.ai import sounds as ai_sounds
from imagesorter.library import fts_term

SAID_ENOUGH = 0.75     # share of the search words a line must hold (all of them for one or two words)
CLOSE_MEANING = 0.8    # a reference sound this close to the search text means the same and does not count
MAX_LINES = 5000       # candidate lines looked at per search

# Everyday sounds a clip is compared against (see the module docstring).
REFERENCE_SOUNDS = (
    "speech", "people talking", "a man speaking", "a woman speaking", "children talking", "a crowd", "laughter",
    "music", "singing", "a guitar", "a piano", "drums", "wind", "rain", "water", "waves", "birds", "a dog", "a cat",
    "traffic", "a car", "an engine", "a motorcycle", "a train", "an airplane", "a helicopter", "footsteps", "a door",
    "clapping", "applause", "cheering", "a baby crying", "breathing", "coughing", "silence", "noise", "static",
    "an alarm", "a siren", "a bell", "a phone ringing", "typing on a keyboard", "a vacuum cleaner", "dishes",
    "cooking", "fireworks", "thunder", "a fan", "an air conditioner", "a microphone", "a whistle", "a horn",
    "insects", "a rooster", "a cow", "a horse", "a sheep", "a pig", "a frog", "a crowd cheering", "a television",
)


# Words that name a sound or something that makes one. A search without any of them
# ("Anna", "Lisbon", "receipt") is not compared with sounds (see the module docstring).
SOUND_WORDS = frozenset("""
    sound sounds noise noisy loud quiet silence silent audio
    dog dogs puppy bark barking woof howl howling growl growling whine whining
    cat cats kitten meow meowing purr purring hiss
    bird birds birdsong chirp chirping tweet song songbird crow crows rooster cock hen chicken chickens cluck
    seagull seagulls gull gulls owl hoot duck ducks quack goose geese pigeon pigeons parrot cuckoo woodpecker
    cow cows moo horse horses neigh gallop galloping hooves sheep lamb baa goat goats pig pigs oink donkey frog
    frogs croak toad
    insect insects cricket crickets cicada cicadas bee bees buzz buzzing fly flies mosquito
    lion roar roaring tiger elephant monkey wolf wolves bear whale dolphin snake rattlesnake
    rain raining rainstorm thunder thunderstorm storm lightning wind windy breeze gust hail
    water waves wave sea ocean surf beach stream river creek brook waterfall fountain drip dripping splash
    splashing pouring bubbling rapids
    fire campfire bonfire crackling crackle fireplace
    car cars truck trucks bus traffic engine engines motor motorcycle motorbike scooter moped tractor
    horn honk honking siren sirens ambulance police firetruck alarm
    train trains railway tram subway metro
    airplane aeroplane plane planes jet aircraft helicopter drone
    boat boats ship ferry
    bicycle bike bell bells doorbell chime chimes gong
    music musical song songs singing sing singer choir chorus concert band orchestra opera karaoke
    guitar piano keyboard violin cello fiddle harp drum drums drummer drumming trumpet saxophone sax flute
    clarinet trombone tuba accordion harmonica bagpipe bagpipes ukulele banjo organ xylophone synthesizer beat
    applause applauding clapping clap claps cheer cheering cheers crowd audience
    laugh laughing laughter giggle giggling chuckle
    cry crying cries sob sobbing scream screaming shout shouting yell yelling whisper whispering
    cough coughing sneeze sneezing snore snoring breath breathing sigh hiccup burp yawn
    baby babies infant toddler
    speech speaking talk talking voice voices conversation chatter
    footsteps footstep steps walking running playing skateboard skateboarding
    door doors knock knocking slam slamming creak creaking
    clock tick ticking
    phone ringing ringtone telephone
    typing keyboard click clicking mouse
    vacuum hoover blender mixer microwave dishwasher washing kettle toilet flush flushing shower faucet tap
    eating chewing crunch crunching drinking sipping slurp slurping brushing
    cooking sizzle sizzling frying chopping
    dishes cutlery glass glasses breaking shatter shattering crack cracking
    saw chainsaw drill drilling hammer hammering construction jackhammer mower lawnmower
    fireworks firework explosion explosions bang gunshot gunshots shots
    whistle whistling hum humming beep beeping buzzer
    fan conditioner heater dryer hairdryer
    radio television tv static
    party birthday wedding
    game match stadium
""".split())


def words(text: str) -> list[str]:
    """Lower-case words without accents ("Bäckerei" -> "backerei"), like the full-text index."""
    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.findall(r"\w+", t)


def _has(line_words: list[str], w: str) -> bool:
    if len(w) < 3:
        return w in line_words
    return any(lw.startswith(w) for lw in line_words)


def sounds_like(text: str) -> bool:
    """Does the search name something that can be heard ("dog barking", "rain", "applause")?"""
    for w in words(text):
        if w in SOUND_WORDS:
            return True
        # "barks", "honked", "dripping": a listed word with an English ending (not "Bella" for "bell")
        for end in _ENDINGS:
            if w.endswith(end) and (w[:-len(end)] in SOUND_WORDS or w[:-len(end) - 1] in SOUND_WORDS):
                return True
    return False


_ENDINGS = ("s", "es", "ed", "ing", "er", "ers")


@dataclass
class Said:
    strength: float    # share of the search words said there (1.2 for the exact phrase)
    at: float
    text: str


def said(conn: sqlite3.Connection, text: str, allowed: set[str] | None = None) -> dict[str, Said]:
    """Videos where the search text is said: content id -> best place."""
    q = words(text)
    if not q:
        return {}
    match = " OR ".join(fts_term(w) for w in dict.fromkeys(q))
    rows = conn.execute(
        "SELECT s.content_id, s.t0, s.text,"
        " (SELECT n.text FROM speech n WHERE n.content_id=s.content_id AND n.t0>s.t0 ORDER BY n.t0 LIMIT 1)"
        " FROM speech_text JOIN speech s ON s.line_id=speech_text.rowid"
        " WHERE speech_text MATCH ? ORDER BY bm25(speech_text) LIMIT ?",
        (match, MAX_LINES),
    ).fetchall()
    need = 1.0 if len(q) <= 2 else SAID_ENOUGH
    phrase = " ".join(q)
    out: dict[str, Said] = {}
    for cid, t0, line, following in rows:
        if allowed is not None and cid not in allowed:
            continue
        lw = words(line)
        both = lw + words(following or "")
        share = max(sum(_has(lw, w) for w in q), sum(_has(both, w) for w in q)) / len(q)
        if share < need:
            continue
        strength = 1.2 if phrase in " ".join(both) else share
        best = out.get(cid)
        if best is None or strength > best.strength or (strength == best.strength and t0 < best.at):
            out[cid] = Said(strength, float(t0), line)
    return out


class SoundCheck:
    """The reference sounds' text vectors, made once per model."""

    def __init__(self) -> None:
        self._refs: np.ndarray | None = None
        self._lock = threading.Lock()

    def refs(self, clap: ai_sounds.Clap) -> np.ndarray:
        with self._lock:
            if self._refs is None:
                self._refs = clap.embed_texts([ai_sounds.QUERY.format(r) for r in REFERENCE_SOUNDS])
            return self._refs

    def heard(self, clap: ai_sounds.Clap, query: np.ndarray, clips: np.ndarray) -> np.ndarray:
        """For clip vectors (rows): does the sound fit the search text? (bool per row)"""
        refs = self.refs(clap)
        other = refs[(refs @ query) < CLOSE_MEANING]
        score = clips @ query
        best_other = (clips @ other.T).max(axis=1) if len(other) else np.full(len(clips), -1.0)
        return (score >= ai_sounds.HEARD) & (score >= best_other)
