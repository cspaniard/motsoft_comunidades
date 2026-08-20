from odoo import fields, models
from odoo.exceptions import ValidationError


class IncomeExpenseStatementWizard(models.TransientModel):
    _name = "motsoft.income.expense.statement.wizard"
    _description = "Wizard - Extracto de cuentas"

    # date_start = fields.Date(string="Fecha inicial", required=True, default=fields.Date.context_today)
    date_start = fields.Date(string="Fecha inicial", required=True, default='2026-07-01')
    date_end = fields.Date(string="Fecha final", required=True, default=fields.Date.context_today)
    company_id = fields.Many2one("res.company", string="Empresa", required=True, default=lambda self: self.env.company)

    def action_print_report(self):
        self.ensure_one()

        if self.date_start > self.date_end:
            raise ValidationError(
                "La fecha inicial no puede ser posterior a la fecha final."
            )

        return self.env.ref(
            "motsoft_comunidades.action_income_expense_statement"
        ).report_action(
            self,
            # data={
            #     "wizard_id": self.id,
            #     "date_start": fields.Date.to_string(self.date_start),
            #     "date_end": fields.Date.to_string(self.date_end),
            #     "company_id": self.company_id.id,
            # },
        )
