"""
A vibrating drum skin, simulated from its equation.

    python drum.py

The damped wave equation says how a stretched skin moves:

    acceleration  =  c^2 * (how curved the skin is here)  -  damping * velocity

    u_tt = c^2 * (u_xx + u_yy) - gamma * u_t

u is the height of the skin at each point. A point that sits lower than its
neighbours gets pulled up, and the other way round. Damping is air and
friction slowly taking the energy out.

The computer cannot handle a smooth skin, so the skin becomes a grid of
points and time becomes small steps. Each slope in the equation is replaced
by a difference between neighbouring grid points. That is the finite
difference method.

It saves:
    drum.gif      the skin moving, in 3D
    result.png    snapshots, plus two checks against known physics
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.animation import FuncAnimation, PillowWriter

here = Path(__file__).parent

# ----- the drum -------------------------------------------------------------
RADIUS = 1.0  # metres
WAVE_SPEED = 1.0  # c: how fast a ripple travels across the skin
DAMPING = 0.4  # gamma: how quickly the motion dies away
N = 121  # grid points across
SECONDS = 12.0

x = np.linspace(-RADIUS, RADIUS, N)
dx = x[1] - x[0]
X, Y = np.meshgrid(x, x)
inside = X**2 + Y**2 < RADIUS**2  # the skin is a circle; the rim is clamped at height 0

# The time step has a hard upper limit. Take bigger steps than a ripple can
# cross one grid square and the simulation blows up (the CFL condition).
dt = 0.5 * dx / WAVE_SPEED  # the limit in 2D is dx / (c * sqrt(2)); this stays well under
steps = int(SECONDS / dt)


def curvature(u):
    """How much lower each point is than the average of its four neighbours (the Laplacian)."""
    out = np.zeros_like(u)
    out[1:-1, 1:-1] = (u[2:, 1:-1] + u[:-2, 1:-1] + u[1:-1, 2:] + u[1:-1, :-2] - 4 * u[1:-1, 1:-1]) / dx**2
    return out


def energy(u, u_before):
    """Energy of motion plus energy stored in the stretch."""
    velocity = (u - u_before) / dt
    # Slopes now, times slopes one step ago: this form is the one the method conserves exactly.
    slope_x = (u[:, 1:] - u[:, :-1]) * (u_before[:, 1:] - u_before[:, :-1]) / dx**2
    slope_y = (u[1:, :] - u[:-1, :]) * (u_before[1:, :] - u_before[:-1, :]) / dx**2
    return 0.5 * dx**2 * (np.sum(velocity**2) + WAVE_SPEED**2 * (np.sum(slope_x) + np.sum(slope_y)))


def simulate(strike_at, damping, record_every=None, steps=steps):
    """Hit the drum at `strike_at` and step forward in time."""
    # The hit: a smooth dent, released from rest.
    u = np.exp(-((X - strike_at[0]) ** 2 + (Y - strike_at[1]) ** 2) / 0.02) * inside
    u_before = u.copy()
    a, b = 1 + damping * dt / 2, 1 - damping * dt / 2
    frames, energies, centre = [], [], []
    for step in range(steps):
        # The whole simulation is this one line: the wave equation, rearranged for "the next moment".
        u_next = (2 * u - b * u_before + (WAVE_SPEED * dt) ** 2 * curvature(u)) / a
        u_next *= inside  # the rim stays clamped
        u_before, u = u, u_next
        energies.append(energy(u, u_before))
        centre.append(u[N // 2, N // 2])
        if record_every and step % record_every == 0:
            frames.append(u.copy())
    return np.array(frames), np.array(energies), np.array(centre)


times = np.arange(steps) * dt
print(f"Grid: {N} x {N} points, {inside.sum():,} on the skin. {steps:,} time steps of {dt * 1000:.1f} ms.\n")

# ---------------------------------------------------------------------------
# Run 1: hit it off-centre, with damping. This is the one that gets animated.
# ---------------------------------------------------------------------------
frames, damped_energy, _ = simulate(strike_at=(0.35, 0.2), damping=DAMPING, record_every=12)

# ---------------------------------------------------------------------------
# Check 1: with damping switched off, energy must not change.
# ---------------------------------------------------------------------------
_, free_energy, centre = simulate(strike_at=(0.0, 0.0), damping=0.0)
drift = np.abs(free_energy / free_energy[0] - 1).max()
print("Check 1: with no damping, energy should stay constant")
print(f"  largest change over {steps:,} steps: {drift:.1e} of the starting energy")

# With damping on, theory says energy falls as exp(-gamma * t).
measured_rate = -np.polyfit(times, np.log(damped_energy), 1)[0]
print(f"  with damping on, energy should fall at rate {DAMPING}: measured {measured_rate:.3f}\n")

# ---------------------------------------------------------------------------
# Check 2: does it ring at the right notes?
# A round drum hit dead centre rings at frequencies set by the zeros of a
# Bessel function: f = zero * c / (2 * pi * R). Those numbers come from
# pen-and-paper maths, not from this code.
# ---------------------------------------------------------------------------
BESSEL_ZEROS = [2.404826, 5.520078, 8.653728]
theory = np.array(BESSEL_ZEROS) * WAVE_SPEED / (2 * np.pi * RADIUS)
# A longer run gives a sharper reading of the notes.
_, _, long_centre = simulate(strike_at=(0.0, 0.0), damping=0.0, steps=int(120.0 / dt))
spectrum = np.abs(np.fft.rfft(long_centre * np.hanning(len(long_centre))))
frequencies = np.fft.rfftfreq(len(long_centre), dt)
print("Check 2: the notes it rings at, against the pen-and-paper answer")
measured = []
for f in theory:
    near = (frequencies > f - 0.08) & (frequencies < f + 0.08)
    i = np.flatnonzero(near)[np.argmax(spectrum[near])]
    # Fine-tune the peak position between FFT bins (parabola through the three points around it).
    l, m, r = np.log(spectrum[i - 1 : i + 2])
    peak = frequencies[i] + 0.5 * (l - r) / (l - 2 * m + r) * (frequencies[1] - frequencies[0])
    measured.append(peak)
    print(f"  theory {f:.4f} Hz   simulation {peak:.4f} Hz   off by {abs(peak - f) / f:.2%}")

# ---------------------------------------------------------------------------
# Pictures: result.png for a light page, result_dark.png for a dark one.
# The look (colours, type) lives in ../_look/look.py and is shared by every project.
# ---------------------------------------------------------------------------
import sys

sys.path.insert(0, str(here.parent / "_look"))
import look
from matplotlib.colors import LinearSegmentedColormap

moments = [0, len(frames) // 12, len(frames) // 4, len(frames) - 1]  # which recorded frames to show
off = [(found - f) / f for found, f in zip(measured, theory)]  # how far each note is from theory
worst = max(abs(o) for o in off)
side = "low" if max(off) < 0 else "high" if min(off) > 0 else "off"
decimals = int(np.floor(-np.log10(drift)))  # how many decimal places the undamped energy holds to

for t in look.modes():
    fig = plt.figure(figsize=(13, 12.4))
    first = look.header(fig, "07  Wave equation: a vibrating drum skin", f"{worst:.2%}",
                        ["is the most any of the drum's first three notes is off", "the pen-and-paper answer, simulated from the equation alone"],
                        [f"{N} x {N} grid", f"{steps:,} time steps of {dt * 1000:.1f} ms", f"damping {DAMPING}, wave speed {WAVE_SPEED:.0f} m/s",
                         "simulated, nothing measured", "NumPy only"], t)
    top = fig.add_gridspec(1, 1, left=0.05, right=0.975, top=first, bottom=0.49)
    low = fig.add_gridspec(1, 2, width_ratios=[5, 7], left=0.05, right=0.975, top=0.322, bottom=0.08, wspace=0.2)

    # The skin seen from above at four moments: orange where it is above rest, blue where it is below.
    host = fig.add_subplot(top[0])
    host.axis("off")
    look.title(host, "Fig 1  The skin from above, at four moments",
               f"The dent spreads as a ring and bounces off the rim.\nAfter {moments[-1] * 12 * dt:.0f} seconds the damping has all but stilled it", t,
               key=[(t.accent, "above its resting height"), (t.series[1], "below")])
    field = LinearSegmentedColormap.from_list("field", [t.series[1], t.surface, t.accent])
    for cell, moment in zip(top[0].subgridspec(1, len(moments), wspace=0.04), moments):
        ax = fig.add_subplot(cell)
        image = ax.imshow(frames[moment], cmap=field, vmin=-0.2, vmax=0.2, origin="lower", extent=[-RADIUS, RADIUS, -RADIUS, RADIUS], interpolation="bilinear")
        rim = plt.Circle((0, 0), RADIUS, facecolor="none", edgecolor=t.quiet, linewidth=0.8)
        ax.add_patch(rim)
        image.set_clip_path(rim)
        ax.set_xlim(-RADIUS * 1.02, RADIUS * 1.02)
        ax.set_ylim(-RADIUS * 1.02, RADIUS * 1.02)
        ax.set_aspect("equal")
        ax.axis("off")
        ax.text(0, -RADIUS * 1.09, f"{moment * 12 * dt:.1f} s after the hit", ha="center", va="top", fontsize=9.5, fontfamily=look.FIGURES, color=t.quiet)

    # Check 1: energy. The theory is the wide pale line, the simulation the thin one drawn on top of it.
    ax = fig.add_subplot(low[0])
    ax.semilogy(times, np.exp(-DAMPING * times), color=t.pale, lw=7, solid_capstyle="butt")
    ax.semilogy(times, damped_energy / damped_energy[0], color=t.accent, lw=1.6)
    ax.semilogy(times, free_energy / free_energy[0], color=t.ink, lw=1.6)
    ax.set_xlim(0, times[-1])
    ax.set_ylim(damped_energy[-1] / damped_energy[0] * 0.6, 2.6)
    ax.minorticks_off()
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0%}" if v >= 0.01 else f"{v:.1%}")
    ax.text(times[-1] * 0.985, 1.22, "damping off: energy does not change", ha="right", va="bottom", fontsize=9.5, color=t.quiet)
    ax.set_xlabel("Seconds after the hit")
    ax.set_ylabel("Energy left, as a share of the start")
    look.figures(ax)
    look.title(ax, "Fig 2  Check 1: energy", f"Energy drains at {measured_rate:.3f} a second, theory says {DAMPING},\nand with damping off it holds to {decimals} decimal places", t,
               key=[(t.accent, "damping on"), (t.pale, "theory"), (t.ink, "damping off")])

    # Check 2: the notes it rings at, against the notes theory predicts.
    ax = fig.add_subplot(low[1])
    for note, (f, found, o) in enumerate(zip(theory, measured, off), start=1):
        ax.axvline(f, color=t.accent, lw=1.2, zorder=1)
        ax.text(f + 0.025, 1.40, f"note {note}", va="top", fontsize=10, color=t.ink)
        ax.text(f + 0.025, 1.305, f"theory {f:.4f} Hz\nfound  {found:.4f} Hz\n{abs(o):.2%} {'low' if o < 0 else 'high'}", va="top", fontsize=9, fontfamily=look.FIGURES,
                color=t.quiet, linespacing=1.4)
    ax.plot(frequencies, spectrum / spectrum.max(), color=t.ink, lw=1.3, zorder=3)
    ax.set_xlim(0, 1.8)
    ax.set_ylim(0, 1.46)
    ax.set_yticks([0, 0.25, 0.5, 0.75, 1])
    ax.set_xlabel("Frequency, Hz")
    ax.set_ylabel("Loudness, as a share of the loudest note")
    look.figures(ax)
    look.title(ax, "Fig 3  Check 2: the notes the drum rings at", f"Its first three notes land within {worst:.2%} of the\npen-and-paper answer, each one slightly {side}", t,
               key=[(t.ink, "what the simulated drum rings at"), (t.accent, "the notes theory predicts")])

    look.footer(fig, "Source: drum.py, which steps the damped wave equation forward on a grid. The theory's notes are the zeros of a Bessel function.", t)
    look.save(fig, here / "result", t)

matplotlib.rc_file_defaults()  # the animation below keeps matplotlib's usual look
shown = np.where(inside, 1.0, np.nan)  # hide the corners outside the circle
skip = 2  # draw every 2nd grid line; the surface looks the same and renders faster

fig = plt.figure(figsize=(6, 5.2))
ax = fig.add_subplot(projection="3d")


def draw(i):
    ax.clear()
    ax.plot_surface(X[::skip, ::skip], Y[::skip, ::skip], (frames[i] * shown)[::skip, ::skip], cmap="coolwarm", vmin=-0.4, vmax=0.4, linewidth=0)
    ax.set_zlim(-1, 1)
    ax.set_axis_off()
    ax.view_init(elev=32, azim=-60 + i * 0.25)
    ax.set_title(f"Drum skin, {i * 12 * dt:.1f} s after the hit")


fig.subplots_adjust(left=0, right=1, bottom=0, top=0.94)
FuncAnimation(fig, draw, frames=len(frames)).save(here / "drum.gif", writer=PillowWriter(fps=20), dpi=70)
print("\nSaved: result.png, drum.gif")
