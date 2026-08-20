# -*- coding: utf-8 -*-
{
    'name': "motsoft_comunidades",

    'summary': "Extensiones para facilitar el trabajar con Comunidades de Propietarios",

    'description': """
Distintos aspectos para trabajar con Comunidades de Propietarios:
  * Informes
    """,

    'author': "My Company",
    'website': "https://www.yourcompany.com",

    # Categories can be used to filter modules in modules listing
    # Check https://github.com/odoo/odoo/blob/15.0/odoo/addons/base/data/ir_module_category_data.xml
    # for the full list
    'category': 'Uncategorized',
    'version': '17.0.0.1',

    # any module necessary for this one to work correctly
    'depends': [
        'base',
        'account',
    ],

    # always loaded
    'data': [
        'security/ir.model.access.csv',
        'report/income_expense_statement_report.xml',
        'wizard/income_expense_statement_wizard_views.xml',
    ],
    # only loaded in demonstration mode
    'demo': [
    ],
}
