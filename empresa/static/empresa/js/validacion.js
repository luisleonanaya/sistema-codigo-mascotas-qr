/* Validación de formularios en el navegador, con mensajes en español.
   El servidor vuelve a validar todo: esto solo avisa antes de enviar. */
(function () {
    "use strict";

    function mensaje(campo) {
        var v = campo.validity;
        var tipo = (campo.type || "").toLowerCase();
        if (v.valueMissing) {
            if (tipo === "checkbox") return "Marca esta casilla para continuar.";
            if (campo.tagName === "SELECT") return "Elige una opción.";
            if (tipo === "file") return "Elige un archivo.";
            return "Este campo es obligatorio.";
        }
        if (v.badInput) {
            if (tipo === "date") return "Escribe una fecha completa.";
            if (tipo === "number") return "Escribe un número.";
            return "El valor no es válido.";
        }
        if (v.typeMismatch) {
            if (tipo === "email") return "Escribe un correo válido, por ejemplo nombre@correo.com.";
            return "El formato no es válido.";
        }
        if (v.tooShort) {
            return "Escribe al menos " + campo.minLength + " caracteres (llevas " + campo.value.length + ").";
        }
        if (v.tooLong) return "No puede pasar de " + campo.maxLength + " caracteres.";
        if (v.patternMismatch) return campo.dataset.patronMensaje || "El formato no es válido.";
        if (v.rangeOverflow) {
            if (tipo === "date") return "La fecha no puede ser posterior a hoy.";
            return "El valor máximo es " + campo.max + ".";
        }
        if (v.rangeUnderflow) return "El valor mínimo es " + campo.min + ".";
        if (v.stepMismatch) return "Escribe un número válido.";
        return campo.validationMessage || "Revisa este campo.";
    }

    function contenedorAviso(campo) {
        var ancla = campo;
        var check = campo.closest(".form-check");
        if (check) ancla = check.lastElementChild || campo;
        var siguiente = ancla.nextElementSibling;
        if (siguiente && siguiente.classList.contains("aviso-cliente")) return siguiente;
        var aviso = document.createElement("div");
        aviso.className = "invalid-feedback aviso-cliente";
        aviso.id = (campo.id || campo.name) + "-aviso";
        ancla.insertAdjacentElement("afterend", aviso);
        return aviso;
    }

    function revisar(campo) {
        if (!campo.willValidate || campo.type === "hidden") return true;
        // Un espacio solo no cuenta como texto escrito.
        if (campo.required && typeof campo.value === "string" && campo.type !== "file" &&
            campo.value.length && !campo.value.trim()) {
            campo.value = "";
        }
        var valido = campo.checkValidity();
        var aviso = contenedorAviso(campo);
        if (valido) {
            campo.classList.remove("is-invalid");
            campo.removeAttribute("aria-invalid");
            aviso.textContent = "";
            aviso.style.display = "";
        } else {
            campo.classList.add("is-invalid");
            campo.setAttribute("aria-invalid", "true");
            campo.setAttribute("aria-describedby", aviso.id);
            aviso.textContent = mensaje(campo);
            aviso.style.display = "block";
        }
        return valido;
    }

    function contador(campo) {
        if (campo.tagName !== "TEXTAREA" || !campo.maxLength || campo.maxLength < 0) return;
        var nota = document.createElement("div");
        nota.className = "form-text text-end contador";
        campo.insertAdjacentElement("afterend", nota);
        var pintar = function () {
            nota.textContent = campo.value.length + " / " + campo.maxLength;
        };
        campo.addEventListener("input", pintar);
        pintar();
    }

    function preparar(form) {
        if (form.dataset.sinValidar !== undefined) return;
        form.noValidate = true;
        var campos = Array.prototype.slice.call(form.elements).filter(function (c) {
            return c.willValidate && c.type !== "hidden" && c.type !== "submit";
        });
        // Al presionar "Enviar", el campo activo pierde el foco antes del clic.
        // Si en ese momento apareciera su aviso, el botón se movería y el clic
        // no llegaría. Por eso, mientras se presiona el botón, el blur no valida.
        var presionandoEnviar = false;
        form.addEventListener("pointerdown", function (evento) {
            if (evento.target.closest("[type=submit]")) {
                presionandoEnviar = true;
                window.setTimeout(function () { presionandoEnviar = false; }, 800);
            }
        });
        campos.forEach(function (campo) {
            contador(campo);
            campo.addEventListener("blur", function () {
                if (presionandoEnviar) return;
                if (campo.value || form.dataset.intentado) revisar(campo);
            });
            campo.addEventListener("input", function () {
                if (campo.classList.contains("is-invalid")) revisar(campo);
            });
            campo.addEventListener("change", function () {
                if (form.dataset.intentado) revisar(campo);
            });
        });
        form.addEventListener("submit", function (evento) {
            form.dataset.intentado = "1";
            var primero = null;
            campos.forEach(function (campo) {
                if (!revisar(campo) && !primero) primero = campo;
            });
            if (primero) {
                evento.preventDefault();
                primero.focus();
                return;
            }
            if (form.dataset.confirmar && !window.confirm(form.dataset.confirmar)) {
                evento.preventDefault();
                delete form.dataset.intentado;
            }
        });
    }

    document.addEventListener("DOMContentLoaded", function () {
        // Errores que mandó el servidor: marca el campo en rojo.
        document.querySelectorAll(".invalid-feedback.d-block").forEach(function (aviso) {
            var campo = aviso.parentElement.querySelector("input, select, textarea");
            if (campo) campo.classList.add("is-invalid");
        });
        document.querySelectorAll("form").forEach(function (form) {
            if ((form.method || "").toLowerCase() === "post" || form.dataset.validar !== undefined) {
                preparar(form);
            }
        });
    });
})();
