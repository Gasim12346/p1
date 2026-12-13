/**
 * System Theme Controller (Light / Dark Mode)
 * Persists preference in localStorage under 'system_theme'.
 */
(function () {
    const STORAGE_KEY = 'system_theme';

    function getPreferredTheme() {
        try {
            const saved = localStorage.getItem(STORAGE_KEY);
            if (saved === 'dark' || saved === 'light') {
                return saved;
            }
        } catch (e) {}
        return 'light';
    }

    function updateToggleButtons(theme) {
        const isDark = theme === 'dark';
        const buttons = document.querySelectorAll('[data-theme-toggle]');
        buttons.forEach(function (btn) {
            const icon = btn.querySelector('.theme-toggle-icon');
            const label = btn.querySelector('.theme-toggle-label');
            if (icon) {
                icon.className = isDark
                    ? 'bi bi-sun-fill theme-toggle-icon theme-icon-sun'
                    : 'bi bi-moon-stars-fill theme-toggle-icon theme-icon-moon';
            }
            if (label) {
                label.textContent = isDark ? 'الوضع النهاري' : 'الوضع الليلي';
            }
            btn.setAttribute(
                'title',
                isDark ? 'التبديل إلى الوضع النهاري (Light Mode)' : 'التبديل إلى الوضع الليلي (Dark Mode)'
            );
            btn.setAttribute('aria-pressed', isDark ? 'true' : 'false');
        });
    }

    function syncChartDefaults(theme) {
        if (typeof Chart !== 'undefined' && Chart.defaults) {
            const isDark = theme === 'dark';
            Chart.defaults.color = isDark ? '#cbd5e1' : '#475569';
            Chart.defaults.borderColor = isDark ? 'rgba(148, 163, 184, 0.15)' : 'rgba(148, 163, 184, 0.25)';
        }
    }

    function markWhiteSurfaces(theme) {
        const isDark = theme === 'dark';
        document.querySelectorAll('.dark-mode-light-surface').forEach(function (el) {
            el.classList.remove('dark-mode-light-surface');
        });
        if (!isDark) return;
        const candidates = document.querySelectorAll('.card, .module-card, .modal-content, [class*="-card"], [style*="background"]');
        candidates.forEach(function (el) {
            const bg = window.getComputedStyle(el).backgroundColor;
            const m = bg && bg.match(/^rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)/);
            if (!m) return;
            const r = parseInt(m[1], 10);
            const g = parseInt(m[2], 10);
            const b = parseInt(m[3], 10);
            const a = m[4] !== undefined ? parseFloat(m[4]) : 1;
            if (a > 0.5 && r >= 235 && g >= 235 && b >= 235) {
                el.classList.add('dark-mode-light-surface');
            }
        });
    }

    window.applySystemTheme = function (theme) {
        const normalized = theme === 'dark' ? 'dark' : 'light';
        document.documentElement.setAttribute('data-bs-theme', normalized);
        try {
            localStorage.setItem(STORAGE_KEY, normalized);
        } catch (e) {}
        updateToggleButtons(normalized);
        syncChartDefaults(normalized);
        requestAnimationFrame(function () {
            markWhiteSurfaces(normalized);
        });
    };

    window.toggleSystemTheme = function () {
        const current = document.documentElement.getAttribute('data-bs-theme') === 'dark' ? 'dark' : 'light';
        const next = current === 'dark' ? 'light' : 'dark';
        window.applySystemTheme(next);
    };

    document.addEventListener('DOMContentLoaded', function () {
        const theme = getPreferredTheme();
        window.applySystemTheme(theme);

        if (typeof MutationObserver !== 'undefined' && document.body) {
            let rafId = null;
            const observer = new MutationObserver(function () {
                if (document.documentElement.getAttribute('data-bs-theme') !== 'dark') return;
                if (rafId) cancelAnimationFrame(rafId);
                rafId = requestAnimationFrame(function () {
                    markWhiteSurfaces('dark');
                });
            });
            observer.observe(document.body, { childList: true, subtree: true });
        }
    });
})();
