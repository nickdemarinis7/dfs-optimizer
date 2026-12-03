from __future__ import annotations

from html import escape

import streamlit as st


def compact_file_uploader(
    action_label: str,
    uploader_label: str,
    *,
    type,
    key: str,
    help: str | None = None,
    accept_multiple_files: bool = False,
    width: str = "stretch",
):
    """Keep secondary file inputs out of the default page layout."""
    existing = st.session_state.get(key)
    with st.popover(
        "File added" if existing else action_label,
        icon=":material/check_circle:" if existing else ":material/upload_file:",
        help=help,
        width=width,
    ):
        if help:
            st.caption(help)
        return st.file_uploader(
            uploader_label,
            type=type,
            key=key,
            accept_multiple_files=accept_multiple_files,
        )


def apply_app_style() -> None:
    """Apply a small, stable layer of product styling over the native theme."""
    st.html(
        """
        <style>
        :root {
            --ls-primary: #6d28d9;
            --ls-primary-dark: #3b0764;
            --ls-secondary: #111827;
            --ls-primary-rgb: 109, 40, 217;
            --ls-secondary-rgb: 17, 24, 39;
            --ls-soft: rgba(109, 40, 217, .09);
            --ls-mark-start: #111827;
            --ls-mark-end: #6d28d9;
            --ls-ink: var(--text-color);
            --ls-muted: color-mix(in srgb, var(--text-color) 62%, transparent);
            --ls-line: color-mix(in srgb, var(--text-color) 14%, transparent);
            --ls-surface: color-mix(in srgb, var(--background-color) 94%, transparent);
            --ls-raised: color-mix(in srgb, var(--secondary-background-color) 76%, var(--background-color));
            --ls-shadow: 0 10px 30px color-mix(in srgb, #020617 10%, transparent);
            --ls-shadow-soft: 0 1px 2px color-mix(in srgb, #020617 8%, transparent),
                0 12px 36px color-mix(in srgb, #020617 7%, transparent);
        }
        /* A focused workspace that still gives dense lineup tables room. */
        .stMainBlockContainer,
        [data-testid="stMainBlockContainer"] {
            max-width: 58rem;
            /* Streamlit Cloud's toolbar overlays the document. Reserve its
               height plus the iPhone safe area so navigation is never hidden. */
            padding-top: calc(4.35rem + env(safe-area-inset-top)) !important;
            padding-bottom: calc(7rem + env(safe-area-inset-bottom));
        }

        /* A restrained product canvas and crisp type hierarchy. */
        .stApp {
            background:
                radial-gradient(circle at 12% -5%, rgba(var(--ls-primary-rgb), .13), transparent 31rem),
                radial-gradient(circle at 90% 16%, rgba(var(--ls-secondary-rgb), .055), transparent 27rem),
                linear-gradient(
                    180deg,
                    var(--background-color) 0%,
                    color-mix(in srgb, var(--background-color) 88%, var(--secondary-background-color)) 100%
                );
            background-attachment: fixed;
        }
        h1, h2, h3, p, label, button, input, textarea {
            letter-spacing: -0.012em;
        }
        h1 { letter-spacing: -0.035em; }
        h2, h3 { letter-spacing: -0.025em; }
        [data-testid="stCaptionContainer"] {
            color: var(--ls-muted);
            line-height: 1.45;
        }

        .st-key-lineup-studio-topbar {
            position: sticky;
            top: calc(3.4rem + env(safe-area-inset-top));
            z-index: 90;
            width: 100%;
            max-width: 100%;
            box-sizing: border-box;
            padding: .48rem .58rem;
            margin: 0 0 1.55rem;
            border: 1px solid var(--ls-line);
            border-radius: 20px;
            background: color-mix(in srgb, var(--background-color) 88%, transparent);
            box-shadow:
                0 1px 0 color-mix(in srgb, var(--text-color) 7%, transparent) inset,
                var(--ls-shadow-soft);
            backdrop-filter: blur(22px) saturate(150%);
            -webkit-backdrop-filter: blur(22px) saturate(150%);
        }
        .st-key-lineup-studio-topbar .stButton > button {
            min-height: 2.45rem;
            padding: .35rem .75rem;
            border: 0;
            background: var(--ls-raised);
            color: var(--ls-ink);
            box-shadow: none;
            white-space: nowrap;
        }
        .lineup-studio-brand {
            display: flex;
            align-items: center;
            gap: .62rem;
            color: var(--ls-ink);
            font-size: .76rem;
            font-weight: 700;
            letter-spacing: .025em;
            white-space: nowrap;
        }
        .lineup-studio-platform {
            display: inline-flex;
            align-items: center;
            min-height: 1.55rem;
            padding: .2rem .55rem;
            border: 1px solid rgba(var(--ls-primary-rgb), .16);
            border-radius: 999px;
            color: var(--ls-primary);
            background: var(--ls-soft);
            font-size: .68rem;
            font-weight: 700;
            letter-spacing: .015em;
        }
        .lineup-studio-mark {
            display: grid;
            place-items: center;
            width: 2.15rem;
            height: 2.15rem;
            border: 1px solid rgba(255, 255, 255, .24);
            border-radius: 12px;
            color: white;
            background: linear-gradient(145deg, var(--ls-mark-start), var(--ls-mark-end));
            box-shadow:
                0 1px 0 rgba(255, 255, 255, .25) inset,
                0 7px 18px rgba(var(--ls-primary-rgb), .24);
            font-size: .68rem;
            letter-spacing: -.04em;
        }
        .lineup-studio-steps {
            display: flex;
            align-items: center;
            gap: .28rem;
        }
        .lineup-studio-utility-label {
            padding: .25rem .65rem;
            border-radius: 999px;
            color: var(--ls-muted);
            background: var(--ls-raised);
            font-size: .74rem;
            font-weight: 600;
        }
        .lineup-studio-step {
            display: flex;
            align-items: center;
            gap: .32rem;
            min-height: 1.9rem;
            padding: .22rem .5rem .22rem .28rem;
            border: 1px solid transparent;
            border-radius: 999px;
            color: var(--ls-muted);
            background: transparent;
            font-size: .68rem;
            font-weight: 650;
        }
        .lineup-studio-step-number {
            display: grid;
            place-items: center;
            width: 1.28rem;
            height: 1.28rem;
            border-radius: 999px;
            color: var(--ls-muted);
            background: var(--ls-raised);
            font-size: .62rem;
        }
        .lineup-studio-step.complete { color: var(--ls-ink); }
        .lineup-studio-step.complete .lineup-studio-step-number {
            color: var(--ls-primary);
            background: var(--ls-soft);
        }
        .lineup-studio-step.active {
            border-color: rgba(var(--ls-primary-rgb), .22);
            color: var(--ls-primary);
            background: var(--ls-soft);
        }
        .lineup-studio-step.active .lineup-studio-step-number {
            color: white;
            background: var(--ls-primary);
        }
        .lineup-studio-summary {
            padding: 1.05rem 1.15rem;
            margin: .2rem 0 1.35rem;
            border: 1px solid rgba(var(--ls-primary-rgb), .13);
            border-radius: 20px;
            background: linear-gradient(
                115deg,
                rgba(var(--ls-primary-rgb), .12),
                color-mix(in srgb, var(--background-color) 91%, transparent) 52%,
                rgba(var(--ls-secondary-rgb), .055)
            );
            box-shadow: var(--ls-shadow-soft);
        }
        .lineup-studio-summary strong {
            display: block;
            margin-bottom: .15rem;
            color: var(--ls-ink);
            font-size: .95rem;
            font-weight: 620;
        }
        .lineup-studio-summary span {
            color: var(--ls-muted);
            font-size: .82rem;
        }
        .lineup-studio-hero {
            position: relative;
            isolation: isolate;
            overflow: hidden;
            padding: 1.25rem 0 1rem;
            margin: -.2rem 0 .95rem;
        }
        .lineup-studio-hero::before {
            content: "";
            position: absolute;
            z-index: -1;
            top: .2rem;
            left: 0;
            width: 2.75rem;
            height: .24rem;
            border-radius: 999px;
            background: linear-gradient(90deg, var(--ls-primary), var(--ls-secondary));
            box-shadow: 0 0 24px rgba(var(--ls-primary-rgb), .24);
        }
        .lineup-studio-hero h1 {
            max-width: 18ch;
            margin: 0 0 .55rem;
            color: var(--ls-ink);
            font-size: clamp(2.15rem, 5vw, 3.35rem);
            font-weight: 720;
            line-height: 1.01;
            letter-spacing: -.052em;
        }
        .lineup-studio-hero p {
            max-width: 34rem;
            margin: 0;
            color: var(--ls-muted);
            font-size: 1.01rem;
            line-height: 1.55;
            letter-spacing: -.018em;
        }
        .lineup-studio-hero.compact {
            padding: .8rem 0 .55rem;
            margin-bottom: .6rem;
        }
        .lineup-studio-hero.compact h1 {
            font-size: clamp(1.85rem, 4vw, 2.55rem);
            margin-bottom: .38rem;
        }
        .lineup-studio-hero.compact p {
            max-width: 40rem;
            font-size: .92rem;
        }
        .lineup-studio-features {
            display: flex;
            flex-wrap: wrap;
            gap: .5rem;
            margin: -.45rem 0 1.4rem;
        }
        .lineup-studio-guide {
            display: flex;
            align-items: flex-start;
            gap: .75rem;
            padding: .9rem 1rem;
            margin: .15rem 0 1.05rem;
            border: 1px solid rgba(var(--ls-primary-rgb), .12);
            border-radius: 18px;
            background: color-mix(in srgb, var(--background-color) 78%, transparent);
            box-shadow: var(--ls-shadow-soft);
        }
        .lineup-studio-guide-number {
            display: grid;
            flex: 0 0 auto;
            place-items: center;
            width: 1.75rem;
            height: 1.75rem;
            border-radius: 999px;
            color: white;
            background: var(--ls-primary);
            font-size: .76rem;
            font-weight: 700;
        }
        .lineup-studio-guide strong {
            display: block;
            margin: .05rem 0 .18rem;
            color: var(--ls-ink);
            font-size: .92rem;
        }
        .lineup-studio-guide p {
            margin: 0;
            color: var(--ls-muted);
            font-size: .83rem;
            line-height: 1.45;
        }
        .lineup-studio-loading {
            overflow: hidden;
            padding: 1rem 1.05rem;
            margin: .2rem 0 1rem;
            border: 1px solid rgba(var(--ls-primary-rgb), .22);
            border-radius: 18px;
            background: linear-gradient(
                135deg,
                rgba(var(--ls-primary-rgb), .11),
                color-mix(in srgb, var(--background-color) 94%, transparent) 58%
            );
            box-shadow: var(--ls-shadow-soft);
        }
        .lineup-studio-loading-head {
            display: flex;
            align-items: center;
            gap: .8rem;
        }
        .lineup-studio-loading-mark {
            position: relative;
            flex: 0 0 auto;
            width: 2rem;
            height: 2rem;
            border: 2px solid rgba(var(--ls-primary-rgb), .22);
            border-top-color: var(--ls-primary);
            border-radius: 50%;
            animation: lineup-studio-spin .85s linear infinite;
        }
        .lineup-studio-loading-copy strong {
            display: block;
            margin-bottom: .1rem;
            color: var(--ls-ink);
            font-size: .92rem;
        }
        .lineup-studio-loading-copy span {
            color: var(--ls-muted);
            font-size: .8rem;
            line-height: 1.35;
        }
        .lineup-studio-loading-track {
            overflow: hidden;
            height: .25rem;
            margin-top: .85rem;
            border-radius: 999px;
            background: color-mix(in srgb, var(--text-color) 11%, transparent);
        }
        .lineup-studio-loading-progress {
            height: 100%;
            border-radius: inherit;
            background: linear-gradient(90deg, var(--ls-primary), var(--ls-secondary));
            transition: width 240ms ease;
        }
        @keyframes lineup-studio-spin { to { transform: rotate(360deg); } }
        @media (prefers-reduced-motion: reduce) {
            .lineup-studio-loading-mark { animation: none; }
            .lineup-studio-loading-progress { transition: none; }
        }
        .lineup-studio-section-label {
            margin: 1.5rem 0 .55rem;
            color: var(--ls-muted);
            font-size: .72rem;
            font-weight: 700;
            letter-spacing: .08em;
            text-transform: uppercase;
        }
        .lineup-studio-feature {
            padding: .5rem .75rem;
            border: 1px solid rgba(var(--ls-primary-rgb), .10);
            border-radius: 999px;
            color: var(--ls-muted);
            background: color-mix(in srgb, var(--background-color) 72%, transparent);
            font-size: .78rem;
            font-weight: 560;
            box-shadow: var(--ls-shadow);
            backdrop-filter: blur(10px);
        }
        .lineup-studio-journey {
            display: grid;
            grid-template-columns: repeat(3, 1fr);
            gap: .65rem;
            margin: .25rem 0 1.5rem;
        }
        .lineup-studio-journey-step {
            padding: .85rem;
            border: 1px solid var(--ls-line);
            border-radius: 16px;
            background: color-mix(in srgb, var(--background-color) 78%, transparent);
        }
        .lineup-studio-journey-step span {
            display: block;
            margin-bottom: .35rem;
            color: var(--ls-primary);
            font-size: .68rem;
            font-weight: 750;
            letter-spacing: .06em;
            text-transform: uppercase;
        }
        .lineup-studio-journey-step strong {
            display: block;
            color: var(--ls-ink);
            font-size: .82rem;
            line-height: 1.25;
        }

        /* Quiet, consistent surfaces instead of a stack of decorative boxes. */
        [data-testid="stVerticalBlockBorderWrapper"] {
            border: 1px solid var(--ls-line);
            background: var(--ls-surface);
            box-shadow: var(--ls-shadow);
            border-radius: 22px;
            backdrop-filter: blur(16px);
            -webkit-backdrop-filter: blur(16px);
        }
        [data-testid="stMetric"] {
            min-width: 8rem;
            padding: .75rem .8rem;
            border: 1px solid var(--ls-line);
            border-radius: 14px;
            background: var(--ls-raised);
        }
        [data-testid="stMetricValue"] {
            font-weight: 620;
            letter-spacing: -0.035em;
        }

        /* Large, calm touch targets. */
        .stButton > button, .stDownloadButton > button {
            min-height: 3.1rem;
            font-weight: 620;
            border-width: 0;
            transition: transform 120ms ease, box-shadow 120ms ease;
        }
        [data-testid="stBaseButton-primary"] {
            background: linear-gradient(135deg, var(--ls-primary), var(--ls-primary-dark));
            box-shadow:
                0 1px 0 rgba(255,255,255,.2) inset,
                0 8px 20px rgba(var(--ls-primary-rgb), .22);
        }
        [data-testid="stTextInput"] input,
        [data-testid="stNumberInput"] input,
        [data-baseweb="select"] > div {
            min-height: 3rem;
        }
        .stButton > button:hover, .stDownloadButton > button:hover {
            transform: translateY(-1px);
            box-shadow: 0 5px 14px rgba(var(--ls-primary-rgb), .16);
        }
        .stButton > button:active, .stDownloadButton > button:active {
            transform: translateY(0);
        }

        /* Let secondary information recede. */
        [data-testid="stExpander"] {
            border: 0;
            border-radius: 0;
            background: transparent;
            box-shadow: inset 0 -1px var(--ls-line);
        }
        [data-testid="stExpander"] summary { padding-left: .1rem; padding-right: .1rem; }
        [data-testid="stPopover"] > button {
            border: 0;
            background: color-mix(in srgb, var(--ls-primary) 8%, var(--secondary-background-color));
            color: var(--ls-ink);
        }
        [data-testid="stFileUploaderDropzone"] {
            min-height: 7.5rem;
            background:
                radial-gradient(circle at 12% 20%, rgba(var(--ls-primary-rgb), .10), transparent 12rem),
                color-mix(in srgb, var(--background-color) 82%, transparent);
            border: 1.5px dashed rgba(var(--ls-primary-rgb), .34);
            border-radius: 18px;
            box-shadow: 0 12px 32px rgba(15, 23, 42, .045);
        }
        .st-key-landing-upload-card {
            margin-top: .35rem;
        }
        .st-key-landing-upload-card [data-testid="stVerticalBlockBorderWrapper"] {
            padding: 1.15rem 1.2rem .95rem;
            border-color: rgba(var(--ls-primary-rgb), .20);
            background: linear-gradient(
                145deg,
                rgba(var(--ls-primary-rgb), .075),
                color-mix(in srgb, var(--background-color) 95%, transparent) 45%
            );
        }
        .st-key-landing-upload-card [data-testid="stFileUploaderDropzone"] {
            min-height: 5.25rem;
            padding-top: .7rem;
            padding-bottom: .7rem;
            border-style: solid;
            background: color-mix(in srgb, var(--background-color) 88%, transparent);
        }
        [data-testid="stDataFrame"] {
            border: 1px solid var(--ls-line);
            border-radius: 16px;
            overflow: hidden;
            box-shadow: 0 12px 30px rgba(30, 45, 65, .055);
        }
        [data-testid="stTabs"] [data-baseweb="tab-list"] {
            gap: .25rem;
            padding: .25rem;
            border-radius: 14px;
            background: var(--ls-raised);
        }
        [data-testid="stTabs"] [role="tab"] {
            min-height: 2.65rem;
            border-radius: 11px;
        }
        [data-testid="stBottom"] {
            padding-bottom: env(safe-area-inset-bottom);
            border-top: 1px solid var(--ls-line);
            background: color-mix(in srgb, var(--background-color) 90%, transparent);
            backdrop-filter: blur(20px) saturate(150%);
            -webkit-backdrop-filter: blur(20px) saturate(150%);
        }
        [data-testid="stAlert"] {
            border: 0;
            border-radius: 14px;
        }
        [data-testid="stSegmentedControl"] {
            padding: .25rem;
            border: 1px solid var(--ls-line);
            border-radius: 12px;
            background: var(--background-color);
        }
        [data-testid="stSegmentedControl"] button[aria-pressed="true"] {
            color: #fff;
            background: var(--ls-primary);
            box-shadow: 0 3px 10px rgba(var(--ls-primary-rgb), .18);
        }
        [data-baseweb="input"]:focus-within,
        [data-baseweb="select"]:focus-within,
        [data-testid="stFileUploaderDropzone"]:focus-within {
            border-color: rgba(var(--ls-primary-rgb), .55) !important;
            box-shadow: 0 0 0 3px var(--ls-soft);
        }
        a { color: var(--ls-primary); }

        @media (max-width: 640px) {
            .stMainBlockContainer,
            [data-testid="stMainBlockContainer"] {
                padding: calc(4.4rem + env(safe-area-inset-top)) .85rem 6.5rem !important;
            }
            h1 { font-size: 2rem !important; }
            [data-testid="stMetricValue"] { font-size: 1.5rem; }
            .st-key-lineup-studio-topbar {
                top: calc(3.25rem + env(safe-area-inset-top));
                margin-bottom: 1.15rem;
                border-radius: 16px;
            }
            .lineup-studio-brand { gap: 0; }
            .lineup-studio-brand-name { display: none; }
            .lineup-studio-platform { margin-left: .45rem; }
            .st-key-lineup-studio-topbar .stButton > button {
                padding: .35rem .62rem;
                transform: none;
            }
            .lineup-studio-step { padding-right: .28rem; }
            .lineup-studio-step-text { display: none; }
            .lineup-studio-hero { margin-bottom: 1.15rem; }
            .lineup-studio-hero h1 {
                max-width: 15ch;
                font-size: 2.05rem;
                line-height: 1.04;
            }
            .lineup-studio-hero p { font-size: .94rem; }
            .lineup-studio-summary { margin-bottom: 1rem; }
            .lineup-studio-guide { padding: .8rem .85rem; }
            .lineup-studio-journey {
                grid-template-columns: 1fr;
                gap: .45rem;
            }
            .lineup-studio-journey-step {
                display: grid;
                grid-template-columns: 2.2rem 1fr;
                align-items: center;
                padding: .65rem .8rem;
            }
            .lineup-studio-journey-step span { margin: 0; }
            [data-testid="stVerticalBlockBorderWrapper"] { border-radius: 17px; }
            [data-testid="stFileUploaderDropzone"] { min-height: 6.5rem; }
            .st-key-landing-upload-card [data-testid="stVerticalBlockBorderWrapper"] {
                padding: .95rem .9rem .75rem;
            }
            .st-key-landing-upload-card [data-testid="stFileUploaderDropzone"] {
                min-height: 4.75rem;
            }
            [data-testid="stDataFrame"] { font-size: .78rem; }
        }
        </style>
        """
    )


def page_kicker(
    step: int | None,
    label: str,
    *,
    home: bool = True,
    total_steps: int = 3,
) -> None:
    slate = st.session_state.get("slate")
    detected_platform = getattr(getattr(slate, "platform", None), "value", None)
    platform_label = (
        "DraftKings" if detected_platform == "draftkings"
        else "FanDuel" if detected_platform == "fanduel"
        else "DFS"
    )
    step_names = ("Set up", "Build", "Review")
    steps = "".join(
        f'<span class="lineup-studio-step '
        f'{"complete" if step and number < step else "active" if number == step else ""}">'
        f'<span class="lineup-studio-step-number">'
        f'{"✓" if step and number < step else number}</span>'
        f'<span class="lineup-studio-step-text">'
        f'{escape(step_names[number - 1] if number <= len(step_names) else f"Step {number}")}'
        f'</span></span>'
        for number in range(1, total_steps + 1)
    )
    with st.container(
        key="lineup-studio-topbar",
        horizontal=True,
        wrap=False,
        horizontal_alignment="distribute",
        vertical_alignment="center",
    ):
        st.html(
            f"""
            <div class="lineup-studio-brand">
                <span class="lineup-studio-mark">LS</span>
                <span class="lineup-studio-brand-name">LINEUP STUDIO</span>
                <span class="lineup-studio-platform">{platform_label}</span>
            </div>
            """
        )
        if step is not None:
            st.html(
                f"""
            <div class="lineup-studio-steps">
                {steps}
            </div>
                """
            )
        else:
            st.html(f'<span class="lineup-studio-utility-label">{escape(label)}</span>')
        if home and st.button(
            "Home",
            icon=":material/home:",
            key=f"home-{label.casefold().replace(' ', '-')}",
        ):
            st.switch_page("app_pages/setup.py")
        if label != "Run history":
            if st.button(
                "Runs",
                icon=":material/history:",
                key=f"runs-{label.casefold().replace(' ', '-')}",
            ):
                st.switch_page("app_pages/run_history.py")


def feature_strip(*features: str) -> None:
    items = "".join(
        f'<span class="lineup-studio-feature">{escape(feature)}</span>'
        for feature in features
    )
    st.html(f'<div class="lineup-studio-features">{items}</div>')


def journey_strip(*steps: str) -> None:
    """Preview the short mobile workflow before the first upload."""
    items = "".join(
        f'<div class="lineup-studio-journey-step"><span>{number:02d}</span>'
        f'<strong>{escape(step)}</strong></div>'
        for number, step in enumerate(steps, 1)
    )
    st.html(f'<div class="lineup-studio-journey">{items}</div>')


def action_guide(number: int | str, title: str, detail: str) -> None:
    """Show the single action that moves the workflow forward."""
    st.html(
        f"""
        <div class="lineup-studio-guide">
            <span class="lineup-studio-guide-number">{escape(str(number))}</span>
            <div>
                <strong>{escape(title)}</strong>
                <p>{escape(detail)}</p>
            </div>
        </div>
        """
    )


def optional_label(label: str = "Optional") -> None:
    st.html(f'<div class="lineup-studio-section-label">{escape(label)}</div>')


def section_intro(title: str, detail: str, *, icon: str | None = None) -> None:
    """Introduce a visible section in plain language."""
    st.subheader(title, icon=icon)
    st.caption(detail)


def summary_strip(title: str, detail: str) -> None:
    st.html(
        f"""
        <div class="lineup-studio-summary">
            <strong>{escape(title)}</strong>
            <span>{escape(detail)}</span>
        </div>
        """
    )


def loading_state(
    target,
    title: str,
    detail: str,
    *,
    step: int = 1,
    total_steps: int = 4,
) -> None:
    """Render compact, user-facing progress into an existing placeholder."""
    progress = max(8, min(100, round(step / max(total_steps, 1) * 100)))
    target.html(
        f"""
        <div class="lineup-studio-loading" role="status" aria-live="polite">
            <div class="lineup-studio-loading-head">
                <span class="lineup-studio-loading-mark" aria-hidden="true"></span>
                <div class="lineup-studio-loading-copy">
                    <strong>{escape(title)}</strong>
                    <span>{escape(detail)}</span>
                </div>
            </div>
            <div class="lineup-studio-loading-track" aria-hidden="true">
                <div class="lineup-studio-loading-progress" style="width: {progress}%"></div>
            </div>
        </div>
        """
    )


def hero(title: str, subtitle: str, *, compact: bool = False) -> None:
    st.html(
        f"""
        <div class="lineup-studio-hero{' compact' if compact else ''}">
            <h1>{escape(title)}</h1>
            <p>{escape(subtitle)}</p>
        </div>
        """
    )


def apply_platform_theme(platform) -> None:
    """Set branded visual tokens after a salary slate identifies the platform."""
    platform_name = getattr(platform, "value", str(platform)).lower()
    if platform_name == "draftkings":
        tokens = {
            "primary": "#218C2A",
            "primary_dark": "#101712",
            "secondary": "#F46A1F",
            "primary_rgb": "33, 140, 42",
            "secondary_rgb": "244, 106, 31",
            "soft": "rgba(33, 140, 42, .11)",
            "mark_start": "#101712",
            "mark_end": "#218C2A",
        }
    else:
        tokens = {
            "primary": "#147CD1",
            "primary_dark": "#07549A",
            "secondary": "#0A3E78",
            "primary_rgb": "20, 124, 209",
            "secondary_rgb": "10, 62, 120",
            "soft": "rgba(20, 124, 209, .11)",
            "mark_start": "#2A9AF4",
            "mark_end": "#07549A",
        }
    st.html(
        f"""
        <style>
        :root {{
            --ls-primary: {tokens['primary']};
            --ls-primary-dark: {tokens['primary_dark']};
            --ls-secondary: {tokens['secondary']};
            --ls-primary-rgb: {tokens['primary_rgb']};
            --ls-secondary-rgb: {tokens['secondary_rgb']};
            --ls-soft: {tokens['soft']};
            --ls-mark-start: {tokens['mark_start']};
            --ls-mark-end: {tokens['mark_end']};
        }}
        </style>
        """
    )
