/**
 * pos.js - Lógica del Punto de Venta (POS) en tiempo real
 */

function escapeHtml(str) {
    return String(str ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

let cart = []; // Array de ítems: { id_variante, id_producto, nombre_producto, nombre_color, nombre_tamano, precio_lista, stock_disponible, cantidad }
let mediosPago = [];
let selectedMedioPagoId = null;
let searchTimeout = null;

document.addEventListener('DOMContentLoaded', () => {
    initMediosPago();
    initSearch();
    loadCatalog('');

    // Atajo: Enter en el buscador de productos agrega el primer resultado disponible
    const searchInput = document.getElementById('pos-search-input');
    if (searchInput) {
        searchInput.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') {
                e.preventDefault();
                const firstAddBtn = document.querySelector('.btn-add-first-variant');
                if (firstAddBtn) {
                    firstAddBtn.click();
                }
            }
        });
    }
});

function initMediosPago() {
    const radioInputs = document.querySelectorAll('input[name="medio_pago_radio"]');
    radioInputs.forEach(radio => {
        if (radio.checked) {
            selectedMedioPagoId = parseInt(radio.value);
        }
        radio.addEventListener('change', () => {
            selectedMedioPagoId = parseInt(radio.value);
            renderCart();
        });
    });
}

function initSearch() {
    const searchInput = document.getElementById('pos-search-input');
    const catSelect = document.getElementById('pos-categoria-select');

    const triggerSearch = () => {
        clearTimeout(searchTimeout);
        searchTimeout = setTimeout(() => {
            const query = searchInput.value.trim();
            const catId = catSelect.value;
            loadCatalog(query, catId);
        }, 250);
    };

    if (searchInput) searchInput.addEventListener('input', triggerSearch);
    if (catSelect) catSelect.addEventListener('change', triggerSearch);
}

async function loadCatalog(query = '', idCategoria = '') {
    const container = document.getElementById('pos-product-list');
    if (!container) return;

    container.innerHTML = Array.from({ length: 3 }).map(() => `
        <div class="card border mb-2 shadow-sm">
            <div class="card-body p-2">
                <div class="d-flex justify-content-between align-items-start mb-2">
                    <div class="w-75">
                        <div class="cf-skeleton mb-2" style="height: 14px; width: 42%;"></div>
                        <div class="cf-skeleton" style="height: 16px; width: 85%;"></div>
                    </div>
                    <div class="cf-skeleton" style="height: 18px; width: 64px;"></div>
                </div>
                <div class="d-flex gap-1 pt-2 border-top">
                    <div class="cf-skeleton" style="height: 28px; width: 110px;"></div>
                    <div class="cf-skeleton" style="height: 28px; width: 110px;"></div>
                </div>
            </div>
        </div>
    `).join('');

    try {
        let url = `/api/ventas/buscar-productos?query=${encodeURIComponent(query)}`;
        if (idCategoria) url += `&id_categoria=${encodeURIComponent(idCategoria)}`;

        const res = await fetch(url);
        const products = await res.json();

        if (products.length === 0) {
            container.innerHTML = `
                <div class="text-center py-4 text-muted">
                    <i class="bi bi-search fs-3 d-block mb-2"></i>
                    No se encontraron productos coincidentes.
                </div>
            `;
            return;
        }

        let html = '';
        products.forEach((p, index) => {
            const hasStock = p.variantes.some(v => v.stock_actual > 0);
            const firstAvailableVariant = p.variantes.find(v => v.stock_actual > 0);

            html += `
                <div class="card border mb-2 shadow-sm product-card ${!hasStock ? 'opacity-75' : ''}">
                    <div class="card-body p-2">
                        <div class="d-flex justify-content-between align-items-start">
                            <div>
                                <span class="badge bg-secondary-subtle text-secondary-emphasis border me-1">${escapeHtml(p.nombre_categoria)}</span>
                                ${p.sku ? `<span class="badge bg-dark-subtle text-dark border me-1"><i class="bi bi-upc me-1"></i>${escapeHtml(p.sku)}</span>` : ''}
                                <strong class="d-block mt-1">${escapeHtml(p.nombre_producto)}</strong>
                                <small class="text-muted">${escapeHtml(p.nombre_material)}</small>
                            </div>
                            <div class="text-end">
                                <span class="fw-bold text-success fs-6">$${p.precio_lista.toFixed(2)}</span>
                                ${index === 0 && firstAvailableVariant ? `
                                    <button class="d-none btn-add-first-variant" 
                                            onclick="addToCart(${firstAvailableVariant.id_variante}, ${p.id_producto}, ${escapeHtml(JSON.stringify(p.nombre_producto))}, ${escapeHtml(JSON.stringify(firstAvailableVariant.nombre_color))}, ${escapeHtml(JSON.stringify(firstAvailableVariant.nombre_tamano))}, ${p.precio_lista}, ${firstAvailableVariant.stock_actual}, ${escapeHtml(JSON.stringify(p.sku || ''))})">
                                    </button>
                                ` : ''}
                            </div>
                        </div>

                        <!-- Variantes disponibles -->
                        <div class="mt-2 pt-2 border-top">
                            <span class="small text-muted d-block mb-1">Seleccionar variante:</span>
                            <div class="d-flex flex-wrap gap-1">
                                ${p.variantes.map(v => {
                                    const available = v.stock_actual > 0;
                                    return `
                                        <button type="button" 
                                                class="btn btn-sm ${available ? 'btn-outline-primary' : 'btn-outline-secondary disabled'} py-1 px-2 text-start"
                                                ${!available ? 'disabled' : ''}
                                                onclick="addToCart(${v.id_variante}, ${p.id_producto}, ${escapeHtml(JSON.stringify(p.nombre_producto))}, ${escapeHtml(JSON.stringify(v.nombre_color))}, ${escapeHtml(JSON.stringify(v.nombre_tamano))}, ${p.precio_lista}, ${v.stock_actual}, ${escapeHtml(JSON.stringify(p.sku || ''))})">
                                            <strong>${escapeHtml(v.nombre_color)}</strong> - ${escapeHtml(v.nombre_tamano)}
                                            <span class="badge ${available ? (v.stock_actual <= v.stock_minimo ? 'bg-danger' : 'bg-success') : 'bg-secondary'} ms-1">
                                                ${v.stock_actual} disp.
                                            </span>
                                        </button>
                                    `;
                                }).join('')}
                            </div>
                        </div>
                    </div>
                </div>
            `;
        });

        container.innerHTML = html;
    } catch (err) {
        container.innerHTML = `
            <div class="alert alert-danger py-2 small">Error al cargar productos: ${escapeHtml(err.message)}</div>
        `;
    }
}

function addToCart(idVariante, idProducto, nombreProducto, nombreColor, nombreTamano, precioLista, stockDisponible, sku = '') {
    const existingIndex = cart.findIndex(item => item.id_variante === idVariante);

    if (existingIndex >= 0) {
        if (cart[existingIndex].cantidad + 1 > stockDisponible) {
            showToast(`No hay más stock disponible para ${nombreProducto} (${nombreColor} - ${nombreTamano}). Stock: ${stockDisponible}`, 'danger');
            return;
        }
        cart[existingIndex].cantidad += 1;
    } else {
        if (stockDisponible <= 0) {
            showToast(`Sin stock para ${nombreProducto} (${nombreColor} - ${nombreTamano})`, 'danger');
            return;
        }
        cart.push({
            id_variante: idVariante,
            id_producto: idProducto,
            sku: sku || '',
            nombre_producto: nombreProducto,
            nombre_color: nombreColor,
            nombre_tamano: nombreTamano,
            precio_lista: parseFloat(precioLista),
            stock_disponible: parseInt(stockDisponible),
            cantidad: 1
        });
    }

    renderCart();
    showToast(`Agregado: ${nombreProducto} (${nombreColor} - ${nombreTamano})`, 'success');
}

function updateQuantity(idVariante, newQty) {
    const item = cart.find(i => i.id_variante === idVariante);
    if (!item) return;

    newQty = parseInt(newQty);
    if (isNaN(newQty) || newQty <= 0) {
        removeFromCart(idVariante);
        return;
    }

    if (newQty > item.stock_disponible) {
        showToast(`Stock insuficiente. Disponible: ${item.stock_disponible} unidad(es)`, 'danger');
        item.cantidad = item.stock_disponible;
    } else {
        item.cantidad = newQty;
    }
    renderCart();
}

function removeFromCart(idVariante) {
    cart = cart.filter(i => i.id_variante !== idVariante);
    renderCart();
}

function clearCart() {
    if (cart.length === 0) return;
    cart = [];
    renderCart();
    showToast('Carrito vaciado.', 'info');
}

function renderCart() {
    const tbody = document.getElementById('pos-cart-tbody');
    const emptyMsg = document.getElementById('pos-cart-empty');
    const cartTable = document.getElementById('pos-cart-table');
    const btnConfirm = document.getElementById('btn-confirm-sale');
    const mobileBar = document.getElementById('pos-mobile-bar');

    if (!tbody) return;

    if (cart.length === 0) {
        emptyMsg.classList.remove('d-none');
        cartTable.classList.add('d-none');
        btnConfirm.disabled = true;
        if (mobileBar) mobileBar.classList.add('d-none');
        updateTotals(0, 0);
        return;
    }

    emptyMsg.classList.add('d-none');
    cartTable.classList.remove('d-none');
    btnConfirm.disabled = false;
    if (mobileBar) mobileBar.classList.remove('d-none');

    let subtotalLista = 0;

    tbody.innerHTML = cart.map(item => {
        const itemSubtotal = item.precio_lista * item.cantidad;
        subtotalLista += itemSubtotal;

        return `
            <tr>
                <td>
                    ${item.sku ? `<span class="badge bg-dark-subtle text-dark border me-1">${escapeHtml(item.sku)}</span>` : ''}
                    <strong class="d-block">${escapeHtml(item.nombre_producto)}</strong>
                    <small class="text-secondary">${escapeHtml(item.nombre_color)} | ${escapeHtml(item.nombre_tamano)}</small>
                </td>
                <td class="text-end text-muted d-none d-sm-table-cell">$${item.precio_lista.toFixed(2)}</td>
                <td style="width: 104px;">
                    <div class="input-group input-group-sm">
                        <button class="btn btn-outline-secondary" type="button" onclick="updateQuantity(${item.id_variante}, ${item.cantidad - 1})">-</button>
                        <input type="number" min="1" max="${item.stock_disponible}" class="form-control text-center px-1" value="${item.cantidad}" onchange="updateQuantity(${item.id_variante}, this.value)">
                        <button class="btn btn-outline-secondary" type="button" onclick="updateQuantity(${item.id_variante}, ${item.cantidad + 1})">+</button>
                    </div>
                </td>
                <td class="text-end fw-bold">$${itemSubtotal.toFixed(2)}</td>
                <td class="text-end">
                    <button class="btn btn-sm btn-outline-danger" onclick="removeFromCart(${item.id_variante})" title="Quitar">
                        <i class="bi bi-x-lg"></i>
                    </button>
                </td>
            </tr>
        `;
    }).join('');

    updateTotals(subtotalLista);
}

function updateTotals(subtotalLista) {
    const subtotalEl = document.getElementById('pos-subtotal');
    const ajusteLabelEl = document.getElementById('pos-ajuste-label');
    const ajusteMontoEl = document.getElementById('pos-ajuste-monto');
    const totalEl = document.getElementById('pos-total');

    if (!subtotalEl || !totalEl) return;

    subtotalEl.textContent = `$${subtotalLista.toFixed(2)}`;

    // Obtener porcentaje del medio de pago seleccionado
    const selectedRadio = document.querySelector('input[name="medio_pago_radio"]:checked');
    const pct = selectedRadio ? parseFloat(selectedRadio.dataset.porcentaje || 0) : 0;

    const factor = 1.0 + (pct / 100.0);
    const totalFinal = subtotalLista * factor;
    const diferencia = totalFinal - subtotalLista;

    if (pct < 0) {
        ajusteLabelEl.textContent = `Descuento (${pct.toFixed(2)}%):`;
        ajusteMontoEl.textContent = `-$${Math.abs(diferencia).toFixed(2)}`;
        ajusteMontoEl.className = 'text-success fw-bold';
    } else if (pct > 0) {
        ajusteLabelEl.textContent = `Recargo (+${pct.toFixed(2)}%):`;
        ajusteMontoEl.textContent = `+$${diferencia.toFixed(2)}`;
        ajusteMontoEl.className = 'text-warning fw-bold';
    } else {
        ajusteLabelEl.textContent = 'Ajuste medio de pago:';
        ajusteMontoEl.textContent = '$0.00';
        ajusteMontoEl.className = 'text-muted';
    }

    totalEl.textContent = `$${totalFinal.toFixed(2)}`;

    const mobileItemsEl = document.getElementById('pos-mobile-items');
    const mobileTotalEl = document.getElementById('pos-mobile-total');
    if (mobileItemsEl) {
        mobileItemsEl.textContent = cart.reduce((acc, i) => acc + i.cantidad, 0);
    }
    if (mobileTotalEl) {
        mobileTotalEl.textContent = `$${totalFinal.toFixed(2)}`;
    }
}

function escapeHtml(text) {
    if (!text) return '';
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}

function openConfirmationModal() {
    if (cart.length === 0) {
        showToast('El carrito está vacío.', 'danger');
        return;
    }

    const selectedRadio = document.querySelector('input[name="medio_pago_radio"]:checked');
    if (!selectedRadio) {
        showToast('Seleccione un medio de pago.', 'danger');
        return;
    }

    // Fecha y hora del ticket
    const fechaEl = document.getElementById('modal-ticket-fecha');
    if (fechaEl) {
        const ahora = new Date();
        fechaEl.textContent = ahora.toLocaleDateString('es-AR') + ' ' + ahora.toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit' }) + ' hs';
    }

    // Calcular subtotales
    let subtotalLista = 0;
    const tbody = document.getElementById('modal-sale-items-tbody');
    tbody.innerHTML = cart.map(item => {
        const itemSubtotal = item.precio_lista * item.cantidad;
        subtotalLista += itemSubtotal;
        return `
            <tr>
                <td class="fw-semibold">
                    ${item.sku ? `<span class="badge bg-dark-subtle text-dark border me-1">${escapeHtml(item.sku)}</span>` : ''}
                    ${escapeHtml(item.nombre_producto)}
                </td>
                <td>
                    <span class="badge bg-secondary-subtle text-secondary-emphasis border me-1">${escapeHtml(item.nombre_color)}</span>
                    <span class="badge bg-primary-subtle text-primary border">${escapeHtml(item.nombre_tamano)}</span>
                </td>
                <td class="text-center fw-bold font-monospace">${item.cantidad}</td>
                <td class="text-end text-muted font-monospace">$${item.precio_lista.toFixed(2)}</td>
                <td class="text-end fw-bold font-monospace">$${itemSubtotal.toFixed(2)}</td>
            </tr>
        `;
    }).join('');

    // Medio de pago y ajustes
    const radioLabel = selectedRadio.closest('.form-check') ? selectedRadio.closest('.form-check').querySelector('label').textContent.trim() : 'Medio de pago';
    const pct = parseFloat(selectedRadio.dataset.porcentaje || 0);
    const factor = 1.0 + (pct / 100.0);
    const totalFinal = subtotalLista * factor;
    const diferencia = totalFinal - subtotalLista;

    document.getElementById('modal-medio-pago').textContent = radioLabel;
    document.getElementById('modal-subtotal-lista').textContent = `$${subtotalLista.toFixed(2)}`;

    const ajusteEl = document.getElementById('modal-ajuste-texto');
    if (pct < 0) {
        ajusteEl.innerHTML = `<span class="badge bg-success-subtle text-success border">Descuento ${pct.toFixed(2)}% (-$${Math.abs(diferencia).toFixed(2)})</span>`;
    } else if (pct > 0) {
        ajusteEl.innerHTML = `<span class="badge bg-warning-subtle text-warning-emphasis border">Recargo +${pct.toFixed(2)}% (+$${diferencia.toFixed(2)})</span>`;
    } else {
        ajusteEl.innerHTML = `<span class="badge bg-secondary-subtle text-secondary border">Sin ajuste (0%)</span>`;
    }

    document.getElementById('modal-total-final').textContent = `$${totalFinal.toFixed(2)}`;

    // Restablecer botón confirmar modal
    const btnModal = document.getElementById('btn-modal-confirm-sale');
    if (btnModal) {
        btnModal.disabled = false;
        btnModal.innerHTML = '<i class="bi bi-check-circle-fill me-1"></i> Confirmar Venta';
    }

    // Abrir modal de confirmación
    const modalEl = document.getElementById('modalConfirmarVenta');
    const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
    modal.show();
}

// Alias para compatibilidad
function confirmSale() {
    openConfirmationModal();
}

async function submitFinalSale() {
    if (cart.length === 0) return;

    const selectedRadio = document.querySelector('input[name="medio_pago_radio"]:checked');
    if (!selectedRadio) return;

    const btnModal = document.getElementById('btn-modal-confirm-sale');
    const originalText = btnModal.innerHTML;
    btnModal.disabled = true;
    btnModal.innerHTML = '<span class="spinner-border spinner-border-sm me-2"></span> Registrando Venta...';

    const payload = {
        id_medio_pago: parseInt(selectedRadio.value),
        items: cart.map(i => ({
            id_variante: i.id_variante,
            cantidad: i.cantidad
        }))
    };

    try {
        const res = await fetch('/ventas', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(payload)
        });

        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Error al procesar la venta.');

        // Ocultar modal y redirigir
        const modalEl = document.getElementById('modalConfirmarVenta');
        const modal = bootstrap.Modal.getInstance(modalEl);
        if (modal) modal.hide();

        window.location.href = `/ventas/${data.id_venta}/comprobante`;
    } catch (err) {
        showToast(err.message, 'danger');
        btnModal.disabled = false;
        btnModal.innerHTML = originalText;
    }
}


// ============================================================================
// ESCÁNER DE CÓDIGO DE BARRAS CON CÁMARA (html5-qrcode)
// ============================================================================

let html5QrCode = null;
let lastScannedCode = null;
let lastScanTimestamp = 0;
let isScannerRunning = false;

function playScanBeep() {
    try {
        const audioCtx = new (window.AudioContext || window.webkitAudioContext)();
        const osc = audioCtx.createOscillator();
        const gain = audioCtx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(1046.5, audioCtx.currentTime); // Tono C6 limpio
        gain.gain.setValueAtTime(0.15, audioCtx.currentTime);
        gain.gain.exponentialRampToValueAtTime(0.001, audioCtx.currentTime + 0.12);
        osc.connect(gain);
        gain.connect(audioCtx.destination);
        osc.start();
        osc.stop(audioCtx.currentTime + 0.12);
    } catch (e) {
        // Ignorar si el navegador restringe audio previo a interacción
    }
}

async function openBarcodeScannerModal() {
    const modalEl = document.getElementById('modalScannerCamara');
    if (!modalEl) return;
    const modal = new bootstrap.Modal(modalEl);
    modal.show();

    // Resetear estados visuales
    document.getElementById('scanner-loading').classList.remove('d-none');
    document.getElementById('scanner-feedback').classList.add('d-none');
    document.getElementById('scanner-variants-container').classList.add('d-none');
    lastScannedCode = null;
    lastScanTimestamp = 0;

    // Iniciar cámara con breve delay para renderizado del modal
    setTimeout(() => {
        iniciarCamaraScanner();
    }, 350);
}

async function iniciarCamaraScanner(cameraId = null) {
    if (typeof Html5Qrcode === 'undefined') {
        showScannerFeedback('No se pudo cargar la librería del escáner. Verifique su conexión a internet.', 'danger');
        document.getElementById('scanner-loading').classList.add('d-none');
        return;
    }

    try {
        if (!html5QrCode) {
            html5QrCode = new Html5Qrcode("barcode-interactive");
        }

        // Listar cámaras disponibles en el selector
        const selectCam = document.getElementById('scanner-camera-select');
        try {
            const devices = await Html5Qrcode.getCameras();
            if (devices && devices.length > 0) {
                selectCam.innerHTML = devices.map(d => `
                    <option value="${escapeHtml(d.id)}" ${cameraId === d.id ? 'selected' : ''}>
                        ${escapeHtml(d.label || `Cámara ${String(d.id).substring(0, 5)}`)}
                    </option>
                `).join('');
            }
        } catch (e) {
            console.warn("No se pudieron listar todas las cámaras:", e);
        }

        // Si ya estaba corriendo, detener primero antes de reiniciar
        if (isScannerRunning) {
            await html5QrCode.stop();
            isScannerRunning = false;
        }

        const config = {
            fps: 15,
            qrbox: (viewfinderWidth, viewfinderHeight) => ({
                width: Math.min(260, Math.max(160, Math.floor(viewfinderWidth * 0.82))),
                height: Math.min(160, Math.max(100, Math.floor(viewfinderHeight * 0.55)))
            }),
            aspectRatio: 1.333333,
            formatsToSupport: [
                Html5QrcodeSupportedFormats.EAN_13,
                Html5QrcodeSupportedFormats.EAN_8,
                Html5QrcodeSupportedFormats.CODE_128,
                Html5QrcodeSupportedFormats.CODE_39,
                Html5QrcodeSupportedFormats.UPC_A,
                Html5QrcodeSupportedFormats.UPC_E,
                Html5QrcodeSupportedFormats.QR_CODE
            ]
        };

        const cameraConfig = cameraId ? { deviceId: { exact: cameraId } } : { facingMode: "environment" };

        await html5QrCode.start(
            cameraConfig,
            config,
            onBarcodeScannedSuccess,
            (errorMessage) => {
                // Frames sin lectura (normal en escaneo continuo)
            }
        );

        isScannerRunning = true;
        document.getElementById('scanner-loading').classList.add('d-none');
    } catch (err) {
        document.getElementById('scanner-loading').classList.add('d-none');
        showScannerFeedback(`No se pudo acceder a la cámara: ${err.message || err}. Asegúrese de permitir el acceso a la cámara en el navegador.`, 'danger');
    }
}

async function cambiarCamaraScanner(cameraId) {
    if (cameraId) {
        document.getElementById('scanner-loading').classList.remove('d-none');
        await iniciarCamaraScanner(cameraId);
    }
}

async function stopBarcodeScanner() {
    if (html5QrCode && isScannerRunning) {
        try {
            await html5QrCode.stop();
        } catch (e) {
            console.warn("Error al detener cámara:", e);
        }
        isScannerRunning = false;
    }
}

async function onBarcodeScannedSuccess(decodedText, decodedResult) {
    const now = Date.now();
    // Cooldown de 1.8 segundos para evitar escaneo múltiple en ráfaga del mismo código
    if (decodedText === lastScannedCode && (now - lastScanTimestamp) < 1800) {
        return;
    }

    lastScannedCode = decodedText;
    lastScanTimestamp = now;
    playScanBeep();

    // Actualizar campo de búsqueda principal del POS
    const searchInput = document.getElementById('pos-search-input');
    if (searchInput) {
        searchInput.value = decodedText;
    }

    showScannerFeedback(`Código leído: ${decodedText} — Buscando en catálogo...`, 'info');

    try {
        const res = await fetch(`/api/ventas/buscar-productos?query=${encodeURIComponent(decodedText)}`);
        const products = await res.json();

        if (!products || products.length === 0) {
            showScannerFeedback(`Código ${decodedText} leído, pero no coincide con ningún producto en el sistema.`, 'warning');
            return;
        }

        // Cargar catálogo visual del POS
        loadCatalog(decodedText);

        const prod = products[0];
        const variantesDisponibles = prod.variantes.filter(v => v.stock_actual > 0);

        if (variantesDisponibles.length === 0) {
            showScannerFeedback(`⚠️ ${prod.nombre_producto} encontrado, pero no tiene stock disponible.`, 'danger');
            return;
        }

        // Caso 1: Solo hay 1 variante disponible -> Se agrega directo al carrito
        if (variantesDisponibles.length === 1) {
            const v = variantesDisponibles[0];
            addToCart(v.id_variante, prod.id_producto, prod.nombre_producto, v.nombre_color, v.nombre_tamano, prod.precio_lista, v.stock_actual);
            showScannerFeedback(`✅ ¡Agregado al carrito! ${prod.nombre_producto} (${v.nombre_color} - ${v.nombre_tamano})`, 'success');

            const modoContinuo = document.getElementById('scanner-continuous-mode').checked;
            if (!modoContinuo) {
                setTimeout(() => {
                    stopBarcodeScanner();
                    const modalEl = document.getElementById('modalScannerCamara');
                    const modal = bootstrap.Modal.getInstance(modalEl);
                    if (modal) modal.hide();
                }, 800);
            }
        } 
        // Caso 2: El producto tiene múltiples variantes (colores/talles) -> Mostrar botones táctiles
        else {
            showScannerFeedback(`📦 ${prod.nombre_producto}: Seleccione variante que está vendiendo:`, 'primary');
            const cont = document.getElementById('scanner-variants-container');
            const btns = document.getElementById('scanner-variants-buttons');
            cont.classList.remove('d-none');

            btns.textContent = '';
            variantesDisponibles.forEach(v => {
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'btn btn-sm btn-outline-primary py-1 px-2 fw-semibold';
                btn.textContent = `${v.nombre_color} - ${v.nombre_tamano} (${v.stock_actual} disp.)`;
                btn.addEventListener('click', () => {
                    agregarVarianteDesdeScanner(
                        v.id_variante, prod.id_producto, prod.nombre_producto,
                        v.nombre_color, v.nombre_tamano, prod.precio_lista, v.stock_actual
                    );
                });
                btns.appendChild(btn);
            });
        }
    } catch (e) {
        showScannerFeedback(`Error al consultar producto: ${e.message}`, 'danger');
    }
}

function agregarVarianteDesdeScanner(idVariante, idProducto, nombreProducto, nombreColor, nombreTamano, precioLista, stockActual) {
    addToCart(idVariante, idProducto, nombreProducto, nombreColor, nombreTamano, precioLista, stockActual);
    showScannerFeedback(`✅ ¡Agregado al carrito! ${nombreProducto} (${nombreColor} - ${nombreTamano})`, 'success');
    document.getElementById('scanner-variants-container').classList.add('d-none');

    const modoContinuo = document.getElementById('scanner-continuous-mode').checked;
    if (!modoContinuo) {
        setTimeout(() => {
            stopBarcodeScanner();
            const modalEl = document.getElementById('modalScannerCamara');
            const modal = bootstrap.Modal.getInstance(modalEl);
            if (modal) modal.hide();
        }, 500);
    }
}

function showScannerFeedback(message, type = 'info') {
    const box = document.getElementById('scanner-feedback');
    if (!box) return;
    box.className = `mt-2 p-2 rounded-2 small text-start alert alert-${type} mb-0`;
    box.textContent = message;
    box.classList.remove('d-none');
}
