"""Rendering styles retained for the existing video renderer and thumbnail system."""
STYLES = {
    "problem_solution": {"accent": "red", "title_color": (255,235,0), "title_y": 0.5, "zoom": 0.08},
    "myth_vs_fact": {"accent": "blue", "title_color": (120,220,255), "title_y": 0.5, "zoom": 0.06},
    "story": {"accent": "green", "title_color": (150,255,150), "title_y": 0.8, "zoom": 0.10},
    "what_if": {"accent": "orange", "title_color": (255,170,60), "title_y": 0.5, "zoom": 0.12},
    "countdown": {"accent": "purple", "title_color": (230,160,255), "title_y": 0.8, "zoom": 0.07},
    "question_answer": {"accent": "teal", "title_color": (100,255,230), "title_y": 0.5, "zoom": 0.09},
}
CAMERAS = ["zoom_in", "zoom_out", "pan_left", "pan_right", "pan_up", "pan_down"]

def get_style(style_id):
    return STYLES.get(style_id) or STYLES["problem_solution"]
