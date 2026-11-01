from app.services.audit_service import AuditService


def test_badge_svg_generation_structure():
    svg = AuditService.generate_badge_svg(score=92.4, grade="A+", label="RepoLens")

    assert svg.startswith("<svg")
    assert svg.endswith("</svg>")
    assert 'aria-label="RepoLens: 92% A+"' in svg
    assert "#4c1" in svg  # Green color for A+


def test_badge_svg_colors_by_grade():
    svg_b = AuditService.generate_badge_svg(score=74.0, grade="B")
    assert "#97ca00" in svg_b

    svg_c = AuditService.generate_badge_svg(score=65.0, grade="C")
    assert "#dfb317" in svg_c

    svg_d = AuditService.generate_badge_svg(score=52.0, grade="D")
    assert "#fe7d37" in svg_d

    svg_f = AuditService.generate_badge_svg(score=30.0, grade="F")
    assert "#e05d44" in svg_f

    svg_unknown = AuditService.generate_badge_svg(score=0.0, grade="unrated")
    assert "#9f9f9f" in svg_unknown


def test_badge_svg_escapes_label_and_value():
    from xml.etree import ElementTree

    from app.services.audit_service import AuditService

    svg = AuditService.generate_badge_svg(
        score=50, grade='<script>alert(1)</script>', label='Repo "&" Lens', value_text=None
    )
    assert "<script>" not in svg
    # Sigue siendo XML bien formado y el texto visible es el original.
    root = ElementTree.fromstring(svg)
    texts = [t.text for t in root.iter("{http://www.w3.org/2000/svg}text")]
    assert 'Repo "&" Lens' in texts
    assert "50% <script>alert(1)</script>" in texts
