---
description: Guardrails for editing Django HTML templates and inline scripts
---

# Django Template & Inline Script Verification Rules

When editing any Django HTML template (especially large templates like `templates/admin_portal/dashboard.html`):

1. **Compile Edited Templates with Django**: Do not rely solely on `python manage.py check`. After your final edit to any `.html` template, verify that Django actually parses and compiles it without `TemplateSyntaxError` by running:
   `python -c "import os, django; os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings'); django.setup(); from django.template.loader import get_template; get_template('<template_relative_path>')"`
2. **Verify No Truncation or Unbalanced Blocks**: Confirm that `{% block ... %}` and `{% endblock %}` tags are balanced and that no truncation markers (such as `... [truncated`) were introduced into the file.
3. **Verify Inline `<script>` Integrity**: When modifying `<script>` blocks inside templates, verify brace/parenthesis balance across every `<script>` block so a syntax error in one module cannot silently break page functions (such as preview switchers or event handlers).
