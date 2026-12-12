/**
 * main.js - Atajos globales, notificaciones toast y modales de confirmación
 */

// Escape HTML global para evitar XSS al construir nodos dinámicos
window.escapeHtml = function escapeHtml(str) {
    return String(str ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
};

// Función global para mostrar Toasts (sin innerHTML sobre texto de usuario)
function showToast(message, type = 'success') {
    const container = document.getElementById('toast-container');
    if (!container) return;

    const bgClass = type === 'success' ? 'text-bg-success' : (type === 'danger' ? 'text-bg-danger' : 'text-bg-primary');
    const toastEl = document.createElement('div');
    toastEl.className = `toast align-items-center ${bgClass} border-0 shadow`;
    toastEl.setAttribute('role', 'alert');
    toastEl.setAttribute('aria-live', 'assertive');
    toastEl.setAttribute('aria-atomic', 'true');

    const wrapper = document.createElement('div');
    wrapper.className = 'd-flex';

    const body = document.createElement('div');
    body.className = 'toast-body';
    const icon = document.createElement('i');
    icon.className = `bi ${type === 'success' ? 'bi-check-circle-fill' : 'bi-exclamation-triangle-fill'} me-2`;
    body.appendChild(icon);
    body.appendChild(document.createTextNode(String(message ?? '')));

    const closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'btn-close btn-close-white me-2 m-auto';
    closeBtn.setAttribute('data-bs-dismiss', 'toast');
    closeBtn.setAttribute('aria-label', 'Cerrar');

    wrapper.appendChild(body);
    wrapper.appendChild(closeBtn);
    toastEl.appendChild(wrapper);

    container.appendChild(toastEl);
    const bsToast = new bootstrap.Toast(toastEl, { delay: 4000 });
    bsToast.show();

    toastEl.addEventListener('hidden.bs.toast', () => {
        toastEl.remove();
    });
}

// Modal genérico de confirmación antes de eliminar
let pendingDeleteAction = null;

function confirmModal(title, message, onConfirmCallback) {
    const modalEl = document.getElementById('genericConfirmModal');
    if (!modalEl) {
        if (confirm(message)) onConfirmCallback();
        return;
    }

    document.getElementById('genericConfirmModalTitle').textContent = title;
    document.getElementById('genericConfirmModalBody').textContent = message;

    const confirmBtn = document.getElementById('genericConfirmModalBtn');
    
    // Clonar botón para remover listeners previos
    const newConfirmBtn = confirmBtn.cloneNode(true);
    confirmBtn.parentNode.replaceChild(newConfirmBtn, confirmBtn);

    const bsModal = new bootstrap.Modal(modalEl);

    newConfirmBtn.addEventListener('click', () => {
        bsModal.hide();
        onConfirmCallback();
    });

    bsModal.show();
}

// Atajos de teclado útiles
document.addEventListener('keydown', (e) => {
    // F2: Acceso rápido a Nueva Venta (POS)
    if (e.key === 'F2') {
        e.preventDefault();
        window.location.href = '/ventas/pos';
    }

    // ESC: Cerrar modales abiertos
    if (e.key === 'Escape') {
        const openModals = document.querySelectorAll('.modal.show');
        openModals.forEach(m => {
            const instance = bootstrap.Modal.getInstance(m);
            if (instance) instance.hide();
        });
    }
});

// Inicialización de tooltips y toasts iniciales si vienen en query params
document.addEventListener('DOMContentLoaded', () => {
    // Inicializar tooltips de Bootstrap
    const tooltipTriggerList = document.querySelectorAll('[data-bs-toggle="tooltip"]');
    tooltipTriggerList.forEach(el => new bootstrap.Tooltip(el));

    // Revisar parámetros de URL por mensajes (ej: ?msg=Guardado con exito&msg_type=success)
    const urlParams = new URLSearchParams(window.location.search);
    const msg = urlParams.get('msg');
    const msgType = urlParams.get('msg_type') || 'success';
    if (msg) {
        showToast(decodeURIComponent(msg), msgType);
        // Limpiar URL sin recargar
        window.history.replaceState({}, document.title, window.location.pathname);
    }

    initResponsiveTableScrollbars();
});

/**
 * Agrega una barra de scroll horizontal superior (sticky) sincronizada
 * a todas las tablas `.table-responsive` que desbordan horizontalmente.
 */
function initResponsiveTableScrollbars() {
    const tables = Array.from(document.querySelectorAll('.table-responsive'));
    if (!tables.length) return;

    const pairs = [];

    tables.forEach((wrapper) => {
        if (wrapper.dataset.topScrollInit === '1') return;
        wrapper.dataset.topScrollInit = '1';

        const bar = document.createElement('div');
        bar.className = 'cf-table-top-scroll d-none';

        const btnLeft = document.createElement('button');
        btnLeft.type = 'button';
        btnLeft.className = 'btn btn-outline-secondary btn-sm cf-table-scroll-btn';
        btnLeft.setAttribute('aria-label', 'Desplazar tabla a la izquierda');
        btnLeft.innerHTML = '<i class="bi bi-chevron-left"></i>';

        const track = document.createElement('div');
        track.className = 'cf-table-top-scroll-track';

        const spacer = document.createElement('div');
        spacer.className = 'cf-table-top-scroll-spacer';
        track.appendChild(spacer);

        const btnRight = document.createElement('button');
        btnRight.type = 'button';
        btnRight.className = 'btn btn-outline-secondary btn-sm cf-table-scroll-btn';
        btnRight.setAttribute('aria-label', 'Desplazar tabla a la derecha');
        btnRight.innerHTML = '<i class="bi bi-chevron-right"></i>';

        bar.appendChild(btnLeft);
        bar.appendChild(track);
        bar.appendChild(btnRight);

        wrapper.parentNode.insertBefore(bar, wrapper);

        let syncing = false;
        track.addEventListener('scroll', () => {
            if (syncing) return;
            syncing = true;
            wrapper.scrollLeft = track.scrollLeft;
            syncing = false;
        });
        wrapper.addEventListener('scroll', () => {
            if (syncing) return;
            syncing = true;
            track.scrollLeft = wrapper.scrollLeft;
            syncing = false;
        });

        btnLeft.addEventListener('click', () => {
            wrapper.scrollBy({ left: -280, behavior: 'smooth' });
        });
        btnRight.addEventListener('click', () => {
            wrapper.scrollBy({ left: 280, behavior: 'smooth' });
        });

        pairs.push({ wrapper, bar, spacer, track });
    });

    function refreshAll() {
        pairs.forEach(({ wrapper, bar, spacer, track }) => {
            const overflow = wrapper.scrollWidth > wrapper.clientWidth + 4;
            if (overflow) {
                spacer.style.width = `${wrapper.scrollWidth}px`;
                bar.classList.remove('d-none');
                track.scrollLeft = wrapper.scrollLeft;
            } else {
                bar.classList.add('d-none');
            }
        });
    }

    refreshAll();
    window.addEventListener('resize', refreshAll);
    setTimeout(refreshAll, 250);
}
