from collections import OrderedDict
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError


class IncomeExpenseStatementReport(models.AbstractModel):
    _name = "report.motsoft_comunidades.income_expense_statement"
    _description = "Extracto de cuentas de comunidades"

    @api.model
    def _get_report_values(self, docids, data=None):

        data = data or {}

        wizard = self.env["motsoft.income.expense.statement.wizard"]

        # Primero intentamos utilizar los docids normales de Odoo.
        wizard = wizard.browse(docids).exists()

        # En nuestro wizard, si Odoo no proporciona docids,
        # recuperamos explícitamente el wizard desde data.

        if not wizard and data.get("wizard_id"):
            wizard = wizard.browse(data["wizard_id"]).exists()

        if not wizard:
            raise UserError(
                "No se ha podido recuperar el wizard del "
                "informe de extracto de cuentas."
            )

        wizard = wizard[:1]

        date_start = (fields.Date.to_date(data.get("date_start")) or wizard.date_start)
        date_end = (fields.Date.to_date(data.get("date_end")) or wizard.date_end)

        company = wizard.company_id or self.env.company
        currency = company.currency_id

        # ---------------------------------------------------------
        # INGRESOS
        # ---------------------------------------------------------

        income = self._get_income_values(company, date_start, date_end)

        # ---------------------------------------------------------
        # PAGOS
        # ---------------------------------------------------------

        expense_groups = self._get_payment_groups(company, date_start, date_end)
        payments_total = sum(group["total"] for group in expense_groups)

        # ---------------------------------------------------------
        # SALDO ANTERIOR
        # ---------------------------------------------------------

        previous_balance = self._get_previous_balance(company, date_start)

        # ---------------------------------------------------------
        # PAGOS POR ADELANTADO
        # ---------------------------------------------------------

        # 1) Saldo a favor del pagador ANTES del periodo estudiado.

        previous_prepayment_balance = (
            self._get_prepayment_balance(company, date_start - timedelta(days=1)))

        # 2) Pagos adelantados NUEVOS generados DENTRO del periodo.

        new_prepayments_in_period = (
            self._get_prepayments_balance_at_date(company, date_end))

        # (opcional, útil para cuadrar/depurar) saldo total a favor
        # del pagador al FINAL del periodo.

        end_prepayment_balance = self._get_prepayment_balance(company, date_end)

        # ---------------------------------------------------------
        # SALDO FINAL
        # ---------------------------------------------------------

        final_balance = (
                previous_balance
                + income["receipts_collected"]
                - payments_total
        )

        # ---------------------------------------------------------
        # FORMATEO
        # ---------------------------------------------------------

        for group in expense_groups:

            group["total_formatted"] = self._format_amount(group["total"], currency)

            for line in group["lines"]:
                line["total_formatted"] = self._format_amount(line["total"], currency)

        return {
            "doc_ids": wizard.ids,
            "doc_model": wizard._name,
            "docs": wizard,

            "company": company,
            "currency": currency,

            "date_start": date_start,
            "date_end": date_end,

            "receipts_total": income["receipts_total"],
            "receipts_pending": income["receipts_pending"],
            "receipts_collected": income["receipts_collected"],

            "receipts_total_formatted": self._format_amount(
                income["receipts_total"],
                currency,
            ),

            "receipts_pending_formatted": self._format_amount(
                income["receipts_pending"],
                currency,
            ),

            "receipts_collected_formatted": self._format_amount(
                income["receipts_collected"],
                currency,
            ),
            # ------------------------------------------------
            "previous_prepayment_balance": previous_prepayment_balance,
            "previous_prepayment_balance_formatted": self._format_amount(
                previous_prepayment_balance,
                currency,
            ),
            "new_prepayments_in_period": new_prepayments_in_period,
            "new_prepayments_in_period_formatted": self._format_amount(
                new_prepayments_in_period,
                currency,
            ),
            "end_prepayment_balance": end_prepayment_balance,
            "end_prepayment_balance_formatted": self._format_amount(
                end_prepayment_balance,
                currency,
            ),
            # ------------------------------------------------

            "expense_groups": expense_groups,
            "payments_total": payments_total,
            "payments_total_formatted": self._format_amount(
                payments_total,
                currency,
            ),
            "previous_balance": previous_balance,
            "previous_balance_formatted": self._format_amount(
                previous_balance,
                currency,
            ),
            "final_balance": final_balance,
            "final_balance_formatted": self._format_amount(
                final_balance,
                currency,
            ),
        }

    # =============================================================
    # INGRESOS
    # =============================================================

    def _get_income_values(self, company, date_start, date_end):

        move = self.env["account.move"]

        # =========================================================
        # RECIBOS PUESTOS AL COBRO / PENDIENTES
        # =========================================================

        result = move.read_group(
            domain=[
                ("company_id", "=", company.id),
                ("move_type", "in", ("out_invoice", "out_refund")),
                ("state", "=", "posted"),
                ("invoice_date", ">=", date_start),
                ("invoice_date", "<=", date_end),
            ],
            fields=["amount_total_signed:sum"],
            groupby=[],
        )

        receipts_total = result[0]["amount_total_signed"] if result else 0.0

        # =========================================================
        # SALDO DEBIDO POR PROPIETARIO A date_end
        # =========================================================

        account = self.env["account.account"].search([
            ("company_id", "=", company.id),
            ("code", "=", "430000"),
        ], limit=1)

        if not account:
            raise UserError(
                _("No se ha encontrado la cuenta 430000 para la compañía %s.")
                % company.display_name
            )

        grouped = self.env["account.move.line"].read_group(
            domain=[
                ("company_id", "=", company.id),
                ("account_id", "=", account.id),
                ("partner_id", "!=", False),
                ("date", "<=", date_end),
                ("parent_state", "=", "posted"),
            ],
            fields=["debit:sum", "credit:sum"],
            groupby=["partner_id"],
        )

        # Saldo de cada propietario ya agregado por SQL: Debe - Haber
        balance_by_partner = {
            g["partner_id"][0]: g["debit"] - g["credit"]
            for g in grouped
        }

        # Solo consideramos propietarios que realmente deben dinero.
        # Los saldos acreedores (pagos por adelantado) NO reducen
        # la deuda de los demás propietarios.

        due_by_partner = {
            partner_id: balance
            for partner_id, balance in balance_by_partner.items()
            if balance > 0
        }

        # Total debido por todos los propietarios deudores
        receipts_pending = sum(due_by_partner.values())

        # =========================================================
        # RECIBOS COBRADOS
        # =========================================================

        move_line = self.env["account.move.line"]

        treasury_lines = move_line.search([
            ("company_id", "=", company.id),
            ("date", ">=", date_start),
            ("date", "<=", date_end),
            ("parent_state", "=", "posted"),
            ("account_id.code", "=like", "57%"),
            ("debit", ">", 0),
        ])

        move_ids = treasury_lines.move_id.ids

        customer_lines = move_line.search([
            ("move_id", "in", move_ids),
            ("account_id.code", "=like", "43%"),
            ("credit", ">", 0),
        ])

        receipts_collected = sum(customer_lines.mapped("credit"))

        return {
            "receipts_total": receipts_total,
            "receipts_pending": receipts_pending,
            "receipts_collected": receipts_collected,
        }

    # =============================================================
    # PAGOS POR ADELANTADO
    # =============================================================
    def _get_partner_balances_430(self, company, up_to_date):
        """
        Devuelve {partner_id: saldo} de la cuenta 430000
        (debe - haber) acumulado hasta 'up_to_date' incluido.

        Saldo negativo = el propietario tiene un importe
        a su favor (ha pagado más de lo que se le ha
        puesto al cobro).
        """

        move_line = self.env["account.move.line"]

        lines = move_line.search([
            ("company_id", "=", company.id),
            ("date", "<=", up_to_date),
            ("parent_state", "=", "posted"),
            ("account_id.code", "=", "430000"),
        ])

        balances = {}

        for line in lines:
            partner_id = line.partner_id.id
            balances.setdefault(partner_id, 0.0)
            balances[partner_id] += line.debit - line.credit

        return balances

    def _get_prepayment_balance(self, company, as_of_date):
        """
        Importe total a favor de los pagadores (suma de los
        saldos negativos de 430000, en valor absoluto) a
        fecha 'as_of_date' incluida.
        """

        balances = self._get_partner_balances_430(company, as_of_date)
        return sum(
            -balance
            for balance in balances.values()
            if balance < 0
        )

    def _get_prepayments_balance_at_date(self, company, date):

        balances = self._get_partner_balances_430(company, date)
        total_favor = 0.0
        for partner_id, balance in balances.items():
            if balance < 0.0:
                total_favor += -balance
        return total_favor

    # =============================================================
    # SALDO DEL PERIODO ANTERIOR
    # =============================================================

    def _get_previous_balance(self, company, date_start):

        move_line = self.env["account.move.line"]

        # El saldo anterior se calcula hasta el día anterior al comienzo del periodo.

        previous_date = date_start - timedelta(days=1)

        lines = move_line.search([
            ("company_id", "=", company.id),
            ("date", "<=", previous_date),
            ("parent_state", "=", "posted"),
            ("account_id.account_type", "=", "asset_cash"),
        ])

        return sum(line.debit - line.credit for line in lines)

    # =============================================================
    # PAGOS
    # =============================================================

    def _get_payment_groups(self, company, date_start, date_end):
        move_line = self.env["account.move.line"]

        domain = [
            ("company_id", "=", company.id),
            ("date", ">=", date_start),
            ("date", "<=", date_end),
            ("parent_state", "=", "posted"),
            "|",
            ("account_id.code", "=", "472000"),
            ("account_id.code", "=like", "6%"),
        ]

        lines = move_line.search(domain)

        groups = OrderedDict()

        has_contact_group: bool = ("contact_group_id" in move_line._fields)

        for line in lines:

            # ---------------------------------------------------------
            # GRUPO
            # ---------------------------------------------------------

            contact_group = (
                line.contact_group_id
                if has_contact_group
                else False
            )

            if contact_group:
                group_key = contact_group.id
                group_name = contact_group.display_name
            else:
                group_key = False
                group_name = "Sin grupo"

            if group_key not in groups:
                groups[group_key] = {
                    "id": group_key,
                    "name": group_name,
                    "total": 0.0,
                    "lines": [],
                    "moves": OrderedDict(),
                }

            group = groups[group_key]

            # ---------------------------------------------------------
            # AGRUPAR POR APUNTE CONTABLE
            # ---------------------------------------------------------

            move = line.move_id
            move_key = move.id

            if move_key not in group["moves"]:
                group["moves"][move_key] = {
                    "date": line.date,
                    "invoice_date": line.invoice_date,
                    "total": 0.0,
                }

            group["moves"][move_key]["total"] += line.balance

            # El total del grupo también conserva el signo.
            group["total"] += line.balance

        # -------------------------------------------------------------
        # Convertimos los apuntes agrupados en las líneas del informe.
        # -------------------------------------------------------------

        for group in groups.values():

            for move_data in group["moves"].values():

                # No mostramos movimientos cuyo resultado sea 0.
                if not move_data["total"]:
                    continue

                group["lines"].append({
                    "line_date": move_data["invoice_date"] or move_data["date"],
                    "total": move_data["total"],
                })

            del group["moves"]

            group["lines"].sort(key=lambda group_line: group_line["line_date"])

        return sorted(
            groups.values(),
            key=lambda each_group: each_group["total"],
            reverse=True,
        )

    # =============================================================
    # FORMATO DE IMPORTE
    # =============================================================

    def _format_amount(self, amount, currency):

        lang = self.env.lang or "es_ES"
        lang_obj = self.env["res.lang"]._lang_get(lang)

        formatted = lang_obj.format("%.2f", amount, grouping=True, monetary=True)

        if currency.position == "before":
            return f"{currency.symbol} {formatted}"

        return f"{formatted} {currency.symbol}"
