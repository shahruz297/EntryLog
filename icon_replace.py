import os
import re

mapping = {
    'bi-plus-circle': 'ph-fill ph-plus-circle',
    'bi-check-circle-fill': 'ph-fill ph-check-circle',
    'bi-circle': 'ph ph-circle',
    'bi-x-circle': 'ph-fill ph-x-circle',
    'bi-trash': 'ph ph-trash',
    'bi-info-circle': 'ph-fill ph-info',
    'bi-plus-lg': 'ph-bold ph-plus',
    'bi-plus': 'ph-bold ph-plus',
    'bi-exclamation-circle-fill': 'ph-fill ph-warning-circle',
    'bi-person': 'ph ph-user',
    'bi-lock': 'ph ph-lock',
    'bi-box-arrow-in-right': 'ph ph-sign-in',
    'bi-gift': 'ph-fill ph-gift',
    'bi-pencil': 'ph-fill ph-pencil-simple',
    'bi-box-arrow-right': 'ph ph-sign-out',
    'bi-house-heart': 'ph-fill ph-house',
    'bi-calendar2-check': 'ph-fill ph-calendar-check',
    'bi-layout-text-sidebar-reverse': 'ph-fill ph-cards',
    'bi-shield-exclamation': 'ph-fill ph-shield-warning',
    'bi-graph-up-arrow': 'ph-bold ph-trend-up',
    'bi-people-fill': 'ph-fill ph-users',
    'bi-arrow-left': 'ph-bold ph-arrow-left',
    'bi-telephone': 'ph-fill ph-phone',
    'bi-envelope': 'ph-fill ph-envelope',
    'bi-calendar3': 'ph-fill ph-calendar-blank',
    'bi-briefcase': 'ph-fill ph-briefcase',
    'bi-calendar-x': 'ph-fill ph-calendar-x',
    'bi-folder-x': 'ph-fill ph-folder-dashed',
    'bi-door-open': 'ph-fill ph-door-open',
    'bi-door-closed': 'ph-fill ph-door',
    'bi-exclamation-triangle-fill': 'ph-fill ph-warning'
}

templates_dir = os.path.join(os.path.dirname(__file__), 'templates', 'bureau')

for filename in os.listdir(templates_dir):
    if filename.endswith('.html'):
        filepath = os.path.join(templates_dir, filename)
        with open(filepath, 'r', encoding='utf-8') as f:
            content = f.read()

        # Update the base.html CSS link
        if filename == 'base.html':
            content = content.replace(
                '<link href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.css" rel="stylesheet"/>',
                '<script src="https://unpkg.com/@phosphor-icons/web"></script>'
            )

        # Replace icons
        for bi_class, ph_class in mapping.items():
            content = re.sub(r'bi\s*' + bi_class, ph_class, content)

        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(content)

print('Icons updated successfully.')
