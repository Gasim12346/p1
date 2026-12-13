/**
 * SmartSearch - محرك البحث الذكي الموحد في النظام
 * يدعم توحيد الحروف العربية (أ/إ/آ -> ا، ة -> ه، ى -> ي، ؤ -> و، ئ -> ي)
 * وإزالة التشكيل والتطويل، وتوحيد الأرقام العربية والفارسية (٠-٩ / ۰-۹ -> 0-9)،
 * والبحث متعدد الكلمات بأي ترتيب، ومسح البحث بزر Escape.
 */
(function (window, document) {
    'use strict';

    function normalize(text) {
        if (text === null || text === undefined) return '';
        return String(text)
            .replace(/[٠-٩]/g, function (d) { return String(d.charCodeAt(0) - 0x0660); })
            .replace(/[۰-۹]/g, function (d) { return String(d.charCodeAt(0) - 0x06F0); })
            .toLowerCase()
            .replace(/[إأآا]/g, 'ا')
            .replace(/ة/g, 'ه')
            .replace(/[ىئ]/g, 'ي')
            .replace(/ؤ/g, 'و')
            .replace(/[\u064B-\u065F\u0670\u0640]/g, '')
            .replace(/\s+/g, ' ')
            .trim();
    }

    function tokenize(query) {
        var norm = normalize(query);
        return norm ? norm.split(' ').filter(Boolean) : [];
    }

    function matches(haystack, query) {
        var tokens = tokenize(query);
        if (tokens.length === 0) return true;
        var normHaystack = normalize(haystack);
        return tokens.every(function (tok) {
            return normHaystack.indexOf(tok) !== -1;
        });
    }

    function escapeHtml(str) {
        if (str === null || str === undefined) return '';
        return String(str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function isSearchInput(el) {
        if (!el || el.tagName !== 'INPUT') return false;
        if (el.dataset.smartSearchSkip === 'true') return false;
        var type = (el.getAttribute('type') || 'text').toLowerCase();
        if (type !== 'text' && type !== 'search') return false;
        if (type === 'search') return true;
        var name = (el.getAttribute('name') || '').toLowerCase();
        var id = (el.getAttribute('id') || '').toLowerCase();
        var ph = el.getAttribute('placeholder') || '';
        return (
            name === 'q' ||
            name === 'session_q' ||
            name === 'archive_q' ||
            name === 'search' ||
            id.indexOf('search') !== -1 ||
            ph.indexOf('بحث') !== -1 ||
            ph.indexOf('ابحث') !== -1 ||
            ph.indexOf('تصفية') !== -1
        );
    }

    function triggerFilterEvents(input) {
        input.dispatchEvent(new Event('input', { bubbles: true }));
        input.dispatchEvent(new Event('keyup', { bubbles: true }));
    }

    function enhanceInput(input) {
        if (!input || input.dataset.smartSearchEnhanced === '1') return;
        if (!isSearchInput(input)) return;
        input.dataset.smartSearchEnhanced = '1';

        if (!input.getAttribute('autocomplete')) {
            input.setAttribute('autocomplete', 'off');
        }

        // Escape key clears the input and triggers filtering
        input.addEventListener('keydown', function (e) {
            if (e.key === 'Escape' && input.value) {
                input.value = '';
                triggerFilterEvents(input);
            }
        });

        // Add inline clear button inside .input-group if not already present
        var parentGroup = input.closest('.input-group');
        if (parentGroup && !parentGroup.querySelector('.smart-search-inline-clear') && !input.closest('.smart-course-search-wrap')) {
            var clearBtn = document.createElement('button');
            clearBtn.type = 'button';
            clearBtn.className = 'btn btn-outline-secondary border-start-0 smart-search-inline-clear';
            clearBtn.title = 'مسح البحث';
            clearBtn.innerHTML = '<i class="bi bi-x-lg"></i>';
            clearBtn.style.display = input.value ? 'inline-flex' : 'none';
            clearBtn.style.alignItems = 'center';

            clearBtn.addEventListener('click', function () {
                input.value = '';
                clearBtn.style.display = 'none';
                triggerFilterEvents(input);
                input.focus();
            });

            input.addEventListener('input', function () {
                clearBtn.style.display = input.value ? 'inline-flex' : 'none';
            });

            if (input.nextSibling) {
                parentGroup.insertBefore(clearBtn, input.nextSibling);
            } else {
                parentGroup.appendChild(clearBtn);
            }
        }
    }

    function enhanceAll(root) {
        var container = root || document;
        var inputs = container.querySelectorAll('input[type="text"], input[type="search"], input:not([type])');
        for (var i = 0; i < inputs.length; i++) {
            enhanceInput(inputs[i]);
        }
    }

    document.addEventListener('DOMContentLoaded', function () {
        enhanceAll(document);
    });

    window.SmartSearch = {
        normalize: normalize,
        tokenize: tokenize,
        matches: matches,
        escapeHtml: escapeHtml,
        enhanceInput: enhanceInput,
        enhanceAll: enhanceAll
    };
})(window, document);
