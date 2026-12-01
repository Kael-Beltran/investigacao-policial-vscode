const tipoSelect = document.getElementById("tipo");
const outroContainer = document.getElementById("outroTipoContainer");
const outroInput = document.getElementById("outroTipo");
const caseForm = document.getElementById("caseForm");

tipoSelect.addEventListener("change", function () {

    const selecionouOutro = this.value === "Outro";

    outroContainer.hidden = !selecionouOutro;

    outroInput.disabled = !selecionouOutro;
    outroInput.required = selecionouOutro;

    if (selecionouOutro) {
        outroInput.focus();
    } else {
        outroInput.value = "";
    }

});

caseForm.addEventListener("submit", function (event) {

    if (tipoSelect.value === "Outro") {

        if (!outroInput.value.trim()) {
            event.preventDefault();
            outroInput.focus();
            outroInput.setCustomValidity("Informe o tipo de ocorrência.");
            outroInput.reportValidity();
            return;
        }

        tipoSelect.disabled = true;

        outroInput.name = "tipo";
        outroInput.disabled = false;
    }

});

outroInput.addEventListener("input", function () {
    this.setCustomValidity("");
});
