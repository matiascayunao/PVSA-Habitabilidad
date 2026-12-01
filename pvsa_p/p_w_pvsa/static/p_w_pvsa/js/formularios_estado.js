(function () {
  function iniciar() {
    document.querySelectorAll('form[data-pvsa-form]').forEach(function (form) {
      if (form.dataset.pvsaInitialized) return;
      form.dataset.pvsaInitialized = 'true';
      const summary = form.querySelector('[data-pvsa-errors]');
      const help = form.querySelector('[data-pvsa-error-help]');
      const statuses = Array.from(form.querySelectorAll('[data-pvsa-status]'));
      const links = summary ? Array.from(summary.querySelectorAll('[data-pvsa-error-target]')).map(function (link) {
        return { link: link, target: document.getElementById(link.dataset.pvsaErrorTarget) };
      }) : [];
      let changed = false;
      let sending = false;

      function controls(scope) {
        return Array.from(scope.querySelectorAll('input, select, textarea'));
      }
      function quantityGroup(control) {
        return control.name ? control.name.match(/^(.*?)(cantidad_mala|cantidad_pendiente|minimo_operativo|cantidad)(_anterior)?$/) : null;
      }
      const errors = Array.from(form.querySelectorAll('[data-pvsa-error-code], .field-error, .errorlist, [data-pvsa-general-error]')).filter(function (node) {
        return !node.closest('#empty-form') && (node.hasAttribute('data-pvsa-error-code') ||
          (!node.querySelector('[data-pvsa-error-code]') && !node.parentElement.closest('.field-error, .errorlist, [data-pvsa-general-error]')));
      }).map(function (node) {
        const wrapper = node.closest('.field-error, .errorlist');
        const control = document.getElementById(node.dataset.pvsaErrorField || (wrapper?.id.endsWith('_error') ? wrapper.id.slice(0, -6) : ''));
        const row = node.closest('.objeto-form');
        const code = node.dataset.pvsaErrorCode || 'server';
        const group = control && quantityGroup(control);
        const quantities = controls(row || form).filter(function (other) {
          const otherGroup = quantityGroup(other);
          return !other.closest('#empty-form') && otherGroup && (!group || (otherGroup[1] === group[1] && otherGroup[3] === group[3]));
        });
        let related = control ? [control] : [];
        if (code === 'cantidad_suma' || code === 'cantidad_minimo') {
          const names = code === 'cantidad_suma' ? ['cantidad', 'cantidad_mala', 'cantidad_pendiente'] : ['cantidad', 'minimo_operativo'];
          related = quantities.filter(function (other) { return names.includes(quantityGroup(other)[2]); });
        }
        return { node: node, control: control, related: related, code: code, stale: false };
      });

      function quantity(control) {
        if (!control || !String(control.value).trim()) return null;
        if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(String(control.value).trim())) return null;
        const number = Number(control.value);
        return Number.isSafeInteger(number) && number >= Number(control.min || control.getAttribute('min') || 0) &&
          number <= Number(control.max || control.getAttribute('max') || 32767) ? number : null;
      }
      function resolved(error) {
        if (error.code === 'catalogo_seleccion' && error.control?.hasAttribute('data-pvsa-catalog-resolved')) {
          return error.control.dataset.pvsaCatalogResolved === 'true';
        }
        const numbers = error.related.map(quantity);
        if (error.code === 'cantidad_suma' || error.code === 'cantidad_minimo') {
          const expected = error.code === 'cantidad_suma' ? 3 : 2;
          if (numbers.length !== expected || numbers.includes(null)) return false;
          const group = {};
          error.related.forEach(function (control, index) { group[quantityGroup(control)[2]] = numbers[index]; });
          return error.code === 'cantidad_suma' ? group.cantidad_mala + group.cantidad_pendiente <= group.cantidad : group.minimo_operativo <= group.cantidad;
        }
        return error.control && quantityGroup(error.control) &&
          ['required', 'invalid', 'decimal', 'min_value', 'max_value'].includes(error.code) && numbers[0] !== null;
      }

      function visible(node) {
        return Boolean(node && node.isConnected && !node.disabled && node.type !== 'hidden' &&
          !node.closest('[hidden], .d-none') && node.getClientRects().length);
      }
      function proxy(node) {
        if (visible(node)) return node;
        return controls(form).find(function (control) {
          return control.dataset.pvsaErrorProxy === node?.id && visible(control);
        }) || null;
      }
      function destination(node) {
        if (!node) return summary;
        const direct = proxy(node);
        if (direct && node.matches('input, select, textarea, button, a[href]')) return direct;
        const invalid = Array.from(node.querySelectorAll('[aria-invalid="true"], [data-pvsa-general-error], .errorlist, .field-error'));
        for (const item of invalid) {
          const control = item.id.endsWith('_error') ? document.getElementById(item.id.slice(0, -6)) : item;
          const target = proxy(control);
          if (target) return target;
        }
        return visible(node) ? node : summary;
      }
      function focusError(node) {
        if (!node || !node.isConnected) return;
        let ancestor = node.parentElement;
        while (ancestor) {
          if (ancestor.matches('details')) ancestor.open = true;
          ancestor = ancestor.parentElement;
        }
        const collapsed = node.closest('.collapse:not(.show)');
        if (collapsed && window.bootstrap?.Collapse) {
          collapsed.addEventListener('shown.bs.collapse', function () { focusError(node); }, { once: true });
          window.bootstrap.Collapse.getOrCreateInstance(collapsed, { toggle: false }).show();
          return;
        }
        const target = destination(node);
        if (!visible(target)) return;
        if (!target.matches('input, select, textarea, button, a[href]')) target.setAttribute('tabindex', '-1');
        target.focus({ preventScroll: true });
        const navbar = document.querySelector('.navbar.sticky-top');
        const offset = navbar ? navbar.getBoundingClientRect().height + 16 : 16;
        const top = Math.max(0, window.scrollY + target.getBoundingClientRect().top - offset);
        const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        window.scrollTo({ top: top, behavior: reduced ? 'auto' : 'smooth' });
      }
      function invalidQuantities() {
        const groups = new Map();
        controls(form).forEach(function (control) {
          if (control.disabled || control.closest('#empty-form')) return;
          const match = quantityGroup(control);
          if (!match || !String(control.value).trim()) return;
          const key = match[1] + (match[3] || '');
          if (!groups.has(key)) groups.set(key, {});
          groups.get(key)[match[2]] = Number(control.value);
        });
        return Array.from(groups.values()).some(function (group) {
          return Number.isFinite(group.cantidad) && (
            (Number.isFinite(group.cantidad_mala) && Number.isFinite(group.cantidad_pendiente) &&
             group.cantidad_mala + group.cantidad_pendiente > group.cantidad) ||
            (Number.isFinite(group.minimo_operativo) && group.minimo_operativo > group.cantidad)
          );
        });
      }
      function refresh() {
        links.forEach(function (item) {
          const exists = item.target?.isConnected;
          if (exists) {
            item.link.dataset.pvsaErrorTarget = item.target.id;
            item.link.setAttribute('href', '#' + item.target.id);
            const row = item.target.id.match(/^(?:id_)?obj-(\d+)-/);
            if (row && /^Objeto \d+:/.test(item.link.textContent)) {
              const label = item.link.textContent.replace(/^Objeto \d+:/, 'Objeto ' + (Number(row[1]) + 1) + ':');
              if (item.link.textContent !== label) item.link.textContent = label;
            }
          }
          const linkedErrors = errors.filter(function (error) {
            return error.control === item.target || item.target?.contains(error.node);
          });
          const stale = linkedErrors.length > 0 && linkedErrors.every(function (error) { return error.stale || !error.node.isConnected; });
          const li = item.link.closest('li');
          if (li) li.hidden = !exists || stale;
        });
        errors.forEach(function (error) {
          if (error.control) {
            error.node.dataset.pvsaErrorField = error.control.id;
            const active = errors.some(function (other) { return other.control === error.control && other.node.isConnected && !other.stale; });
            if (active) error.control.setAttribute('aria-invalid', 'true');
            else error.control.removeAttribute('aria-invalid');
            if (error.code === 'catalogo_seleccion') {
              const relatedErrors = errors.filter(function (other) { return other.control === error.control; });
              const wrappers = relatedErrors.map(function (other) { return other.node.closest('.field-error, .errorlist')?.id; }).filter(Boolean);
              const activeWrappers = relatedErrors.filter(function (other) { return other.node.isConnected && !other.stale; }).map(function (other) { return other.node.closest('.field-error, .errorlist')?.id; }).filter(Boolean);
              const targets = [error.control, ...controls(form).filter(function (control) { return control.dataset.pvsaErrorProxy === error.control.id; })];
              targets.forEach(function (target) {
                if (active) target.setAttribute('aria-invalid', 'true');
                else target.removeAttribute('aria-invalid');
                target.classList.toggle('is-invalid', active);
                const descriptions = (target.getAttribute('aria-describedby') || '').split(/\s+/).filter(function (id) { return id && !wrappers.includes(id); });
                const ids = Array.from(new Set(descriptions.concat(activeWrappers)));
                if (ids.length) target.setAttribute('aria-describedby', ids.join(' '));
                else target.removeAttribute('aria-describedby');
              });
            }
          }
        });
        form.querySelectorAll('.field-error, [data-pvsa-general-error]').forEach(function (wrapper) {
          const contained = errors.filter(function (error) { return wrapper.contains(error.node); });
          if (contained.length) wrapper.hidden = contained.every(function (error) { return error.stale; });
        });
        const known = errors.some(function (error) { return error.node.isConnected && !error.stale; });
        const nativeInvalid = controls(form).some(function (control) {
          return !control.disabled && !control.closest('#empty-form') && control.willValidate && !control.validity.valid;
        });
        let text = 'Pendiente de validación al guardar.';
        if (sending) text = 'Enviando. Espera la respuesta del servidor.';
        else if (known || nativeInvalid || invalidQuantities()) text = 'Revisa los datos antes de guardar.';
        else if (changed || summary) text = 'Cambios pendientes de validar al guardar.';
        statuses.forEach(function (node) {
          if (node.textContent !== text) node.textContent = text;
          node.classList.toggle('text-danger', !sending && (known || nativeInvalid || invalidQuantities()));
        });
        if (help && changed) {
          const text = known ? 'Revisa los errores que siguen señalados. Los cambios requieren otra validación del servidor.' : 'Los cambios requieren otra validación del servidor al guardar.';
          if (help.textContent !== text) help.textContent = text;
        }
      }
      function edited(event) {
        changed = true;
        errors.forEach(function (error) {
          if (!error.related.includes(event.target)) return;
          error.stale = Boolean(resolved(error));
          error.node.hidden = error.stale;
        });
        refresh();
      }
      links.forEach(function (item) {
        item.link.addEventListener('click', function (event) {
          event.preventDefault();
          focusError(item.target);
        });
      });
      form.addEventListener('input', edited);
      form.addEventListener('change', edited);
      form.addEventListener('invalid', refresh, true);
      form.addEventListener('pvsa:filas-cambiadas', function () { changed = true; refresh(); });
      form.addEventListener('submit', function (event) {
        if (event.defaultPrevented) return;
        if (sending) { event.preventDefault(); return; }
        sending = true;
        form.setAttribute('aria-busy', 'true');
        refresh();
        queueMicrotask(function () {
          if (event.defaultPrevented) {
            sending = false;
            form.removeAttribute('aria-busy');
            refresh();
          }
        });
      });
      window.addEventListener('pageshow', function () {
        sending = false;
        form.removeAttribute('aria-busy');
        refresh();
      });
      new MutationObserver(refresh).observe(form, { childList: true, subtree: true });
      refresh();
      if (summary) focusError(summary);
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', iniciar, { once: true });
  else iniciar();
})();