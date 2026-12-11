"""Shared OSC contract between the CPU trackers and Unity (OscPerformerReceiver.cs).

Every position is NORMALISED to [-1, 1] on each axis, in a Unity-style frame:
    x: + = stage right as seen from the audience/camera (mirrored webcam)
    y: + = up
    z: + = away from the camera (upstage)
Unity's StageCoordinateMapper scales this to the 12 x 8 x 6 m virtual stage.

Angles are degrees, Unity Euler convention (applied Z, then X, then Y), i.e.
Quaternion.Euler(pitch, yaw, roll) in Unity:
    pitch = rotation about X (+ = nose down / diving)
    yaw   = rotation about Y (+ = turning right)
    roll  = rotation about Z
They describe the PERFORMER BODY. Body frame: +Z = head (body axis), +Y = back, +X = right.
    (0, 0, 0)     = lying horizontal, head upstage (+z), back up (the proxy's rest pose)
    (-90, 180, 0) = upright, head up, chest facing the audience/camera
    pitch -90 / +90 = body axis vertical (head up / head down). Yaw and roll are degenerate
    there (gimbal lock); Unity rebuilds a quaternion, so any equivalent triple is fine.
How a tracker maps its sensor onto the body is the tracker's business (see the --rest
option of tracker_aruco_6dof.py).

/stage/pose (s name) is the hand POSE the tracker recognises, by name, as defined in
gestures.yaml (e.g. "fist", "v", "two_together", "open"; "none" = no pose / no hand). Sent on
change and repeated once per second; Unity treats it as "none" when it stops arriving.

/stage/event (s name, f dx, f dy, f dz) is a one-shot EVENT by name, also from gestures.yaml
(e.g. "swipe2" = index + middle held together and swiped). dx dy dz is a unit direction in the
same normalised stage frame as the positions (x + = stage right, y + = up, z + = upstage), or
0 0 0 for events without a direction. Sent once (UDP on localhost), not repeated.
Unity decides what each name does (FishBoids "Gesture bindings", GestureTrigger components),
so a new gesture needs no change in this contract.

/stage/hand/left and /stage/hand/right (i tracked, f x, f y, f z, f curl) are the person's two
hands (real left / right, MediaPipe handedness corrected for mirroring). x y z are normalised
exactly like /stage/performer/pos (palm centre, palm size for z); curl is 0 = flat open hand ..
1 = tight fist (mean bend of the index..pinky joints). Sent every processed frame while the hand
is visible; when it disappears tracked 0 is sent once (with the last x y z curl), and keep_alive()
resends the last state of each hand once per second. Two separate addresses (no string argument)
so Unity does not allocate per packet. When BOTH hands are cupped the tracker sends the pose
"two_cupped" on /stage/pose (gestures.yaml, section two_hand_poses).
curl = -1 (CURL_UNKNOWN) means "not measured": the body tracker (tracker_stage_projector.py)
sees only wrists from 3-5 m, not fingers. Unity then ignores the curl and relies on the named
pose (/stage/pose) alone; values 0..1 keep their meaning.

Legacy (still accepted by Unity, ignored while /stage/pose arrives):
/stage/performer/gesture (i mode): 0 = free ("open"), 1 = gather ("fist"), 2 = orbit ("v").
/stage/performer/swipe (f dx, f dy, f dz): same as /stage/event "swipe2".
"""

import math

from pythonosc.udp_client import SimpleUDPClient

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9000

ADDR_POS = "/stage/performer/pos"          # f x, f y, f z
ADDR_POSE6D = "/stage/performer/pose6d"    # f x, f y, f z, f pitch, f yaw, f roll
ADDR_TRACKED = "/stage/performer/tracked"  # i 1 = target visible, 0 = lost
ADDR_GESTURE = "/stage/performer/gesture"  # i mode (GESTURE_*, legacy)
ADDR_SWIPE = "/stage/performer/swipe"      # f dx, f dy, f dz (legacy, = event "swipe2")
ADDR_POSE_NAME = "/stage/pose"             # s name (gestures.yaml pose, "none" = no pose)
ADDR_EVENT = "/stage/event"                # s name, f dx, f dy, f dz (one-shot, direction or 0 0 0)
POSE_NONE = "none"
ADDR_HAND_LEFT = "/stage/hand/left"        # i tracked, f x, f y, f z, f curl (person's real left hand)
ADDR_HAND_RIGHT = "/stage/hand/right"      # i tracked, f x, f y, f z, f curl (person's real right hand)
HAND_ADDRESSES = {"left": ADDR_HAND_LEFT, "right": ADDR_HAND_RIGHT}
CURL_UNKNOWN = -1.0  # curl argument of /stage/hand/*: the tracker cannot measure finger curl
ADDR_TIMECODE = "/show/timecode"           # f seconds, s "HH:MM:SS:FF"

GESTURE_FREE, GESTURE_GATHER, GESTURE_ORBIT = 0, 1, 2
GESTURE_NAMES = {GESTURE_FREE: "free", GESTURE_GATHER: "gather", GESTURE_ORBIT: "orbit"}


def clamp(v, lo=-1.0, hi=1.0):
    return lo if v < lo else hi if v > hi else v


def remap(v, a, b):
    """Map v from [a, b] to [-1, 1] and clamp."""
    if b == a:
        return 0.0
    return clamp((v - a) / (b - a) * 2.0 - 1.0)


# --- rotation helpers (Unity convention: left-handed, y up, R = Ry(yaw) * Rx(pitch) * Rz(roll),
# matrices act on column vectors; quaternions are (x, y, z, w) like UnityEngine.Quaternion).

def matrix_from_unity_euler(pitch, yaw, roll):
    """3x3 rotation (nested lists) equal to Unity's Quaternion.Euler(pitch, yaw, roll)."""
    p, y, r = math.radians(pitch), math.radians(yaw), math.radians(roll)
    cp, sp, cy, sy, cr, sr = math.cos(p), math.sin(p), math.cos(y), math.sin(y), math.cos(r), math.sin(r)
    return [
        [cy * cr + sy * sp * sr, -cy * sr + sy * sp * cr, sy * cp],
        [cp * sr, cp * cr, -sp],
        [-sy * cr + cy * sp * sr, sy * sr + cy * sp * cr, cy * cp],
    ]


def unity_euler_from_matrix(m):
    """(pitch, yaw, roll) degrees with Quaternion.Euler(pitch, yaw, roll) == m.
    Robust at pitch +-90 (body axis vertical): there roll is folded into yaw."""
    horiz = math.hypot(m[0][2], m[2][2])  # = cos(pitch)
    pitch = math.atan2(-m[1][2], horiz)
    if horiz > 1e-6:
        yaw = math.atan2(m[0][2], m[2][2])
        roll = math.atan2(m[1][0], m[1][1])
    else:  # gimbal lock
        yaw = math.atan2(-m[2][0], m[0][0])  # = yaw + roll (pitch -90) or yaw - roll (pitch +90)
        roll = 0.0
    return math.degrees(pitch), math.degrees(yaw), math.degrees(roll)


def matrix_look_rotation(forward, up_hint):
    """Like Unity's Quaternion.LookRotation(forward, up) but as a matrix [right | up | forward]."""
    f = _normalise(forward)
    r = _normalise(_cross(up_hint, f))
    if r is None:  # up_hint parallel to forward: pick any perpendicular
        r = _normalise(_cross((0.0, 0.0, 1.0) if abs(f[2]) < 0.9 else (1.0, 0.0, 0.0), f))
    u = _cross(f, r)
    return [[r[0], u[0], f[0]], [r[1], u[1], f[1]], [r[2], u[2], f[2]]]


def quat_from_matrix(m):
    t = m[0][0] + m[1][1] + m[2][2]
    if t > 0.0:
        s = math.sqrt(t + 1.0) * 2.0
        q = ((m[2][1] - m[1][2]) / s, (m[0][2] - m[2][0]) / s, (m[1][0] - m[0][1]) / s, 0.25 * s)
    elif m[0][0] > m[1][1] and m[0][0] > m[2][2]:
        s = math.sqrt(1.0 + m[0][0] - m[1][1] - m[2][2]) * 2.0
        q = (0.25 * s, (m[0][1] + m[1][0]) / s, (m[0][2] + m[2][0]) / s, (m[2][1] - m[1][2]) / s)
    elif m[1][1] > m[2][2]:
        s = math.sqrt(1.0 + m[1][1] - m[0][0] - m[2][2]) * 2.0
        q = ((m[0][1] + m[1][0]) / s, 0.25 * s, (m[1][2] + m[2][1]) / s, (m[0][2] - m[2][0]) / s)
    else:
        s = math.sqrt(1.0 + m[2][2] - m[0][0] - m[1][1]) * 2.0
        q = ((m[0][2] + m[2][0]) / s, (m[1][2] + m[2][1]) / s, 0.25 * s, (m[1][0] - m[0][1]) / s)
    return q


def matrix_from_quat(q):
    x, y, z, w = q
    return [
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ]


def quat_slerp(a, b, t):
    d = sum(i * j for i, j in zip(a, b))
    if d < 0.0:
        b, d = tuple(-v for v in b), -d
    if d > 0.9995:
        q = tuple(i + (j - i) * t for i, j in zip(a, b))
    else:
        th = math.acos(min(1.0, d))
        sa, sb = math.sin((1 - t) * th), math.sin(t * th)
        q = tuple((i * sa + j * sb) / math.sin(th) for i, j in zip(a, b))
    n = math.sqrt(sum(v * v for v in q))
    return tuple(v / n for v in q)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _normalise(v):
    n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    return None if n < 1e-9 else (v[0] / n, v[1] / n, v[2] / n)


class StageOscSender:
    def __init__(self, host=DEFAULT_HOST, port=DEFAULT_PORT):
        self.client = SimpleUDPClient(host, port)
        self._last_tracked = None
        self._last_gesture = None
        self._last_pose = None
        self._hand_state = {}  # side -> [tracked 0/1, x, y, z, curl] last sent

    def keep_alive(self):
        """Call once per second: the next tracked() / gesture() / pose() is resent even if unchanged,
        and the last state of each hand is resent now (so a lost hand keeps saying tracked 0)."""
        self._last_tracked = None
        self._last_gesture = None
        self._last_pose = None
        for side, state in self._hand_state.items():
            self.client.send_message(HAND_ADDRESSES[side], state)

    def hand(self, side, tracked, x=0.0, y=0.0, z=0.0, curl=0.0):
        """One hand ("left" / "right"). tracked: sent every call. Not tracked: tracked 0 with the last
        x y z curl is sent once on loss (then only by keep_alive()); the arguments are ignored."""
        side = str(side).lower()
        if side not in HAND_ADDRESSES:
            raise ValueError(f"hand side '{side}' (use left / right)")
        last = self._hand_state.get(side)
        if tracked:
            state = [1, float(x), float(y), float(z), float(curl)]
        else:
            if last is not None and last[0] == 0:
                return  # loss already reported
            state = [0] + (last[1:] if last is not None else [0.0, 0.0, 0.0, 0.0])
        self._hand_state[side] = state
        self.client.send_message(HAND_ADDRESSES[side], state)

    def pose(self, name):
        """Current named pose (gestures.yaml), "none" = no pose. Sent on change, plus keep_alive()."""
        name = str(name) if name else POSE_NONE
        if name != self._last_pose:
            self.client.send_message(ADDR_POSE_NAME, name)
            self._last_pose = name

    def event(self, name, dx=0.0, dy=0.0, dz=0.0):
        """One named event; (dx, dy, dz) is normalised here, or 0 0 0 for no direction."""
        n = math.sqrt(dx * dx + dy * dy + dz * dz)
        d = (dx / n, dy / n, dz / n) if n > 1e-9 else (0.0, 0.0, 0.0)
        self.client.send_message(ADDR_EVENT, [str(name), float(d[0]), float(d[1]), float(d[2])])

    def gesture(self, mode):
        mode = int(mode)
        if mode != self._last_gesture:  # only send on change, plus keep_alive()
            self.client.send_message(ADDR_GESTURE, mode)
            self._last_gesture = mode

    def swipe(self, dx, dy, dz=0.0):
        """One swipe event: the fish school swims along (dx, dy, dz) (normalised here)."""
        n = math.sqrt(dx * dx + dy * dy + dz * dz)
        if n < 1e-9:
            return
        self.client.send_message(ADDR_SWIPE, [float(dx / n), float(dy / n), float(dz / n)])

    def tracked(self, visible):
        flag = 1 if visible else 0
        if flag != self._last_tracked:  # only send on change, plus keep-alive from callers
            self.client.send_message(ADDR_TRACKED, flag)
            self._last_tracked = flag

    def pos(self, x, y, z):
        self.client.send_message(ADDR_POS, [float(x), float(y), float(z)])

    def pose6d(self, x, y, z, pitch, yaw, roll):
        self.client.send_message(
            ADDR_POSE6D,
            [float(x), float(y), float(z), float(pitch), float(yaw), float(roll)],
        )

    def timecode(self, seconds, fps=30):
        total_frames = int(seconds * fps)
        ff = total_frames % fps
        ss = (total_frames // fps) % 60
        mm = (total_frames // (fps * 60)) % 60
        hh = total_frames // (fps * 3600)
        self.client.send_message(
            ADDR_TIMECODE, [float(seconds), f"{hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}"]
        )
