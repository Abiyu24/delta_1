from odoo import models, fields, api, _
from odoo.exceptions import UserError, ValidationError


class ProformaInvoices(models.Model):
    _name = 'proforma.invoices'
    _description = 'Proforma Invoices'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'proforma_invoice_date desc'

    # Fields
    name = fields.Char(string="Proforma Reference", required=True, copy=False, readonly=True,
                       default=lambda self: _('New'))
    foreign_rfq_id = fields.Many2one('foreign.create.rfq', string="Foreign RFQ", readonly=True)

    proforma_invoice_no = fields.Char(string="Proforma Invoice Number")
    proforma_invoice_date = fields.Date(string="Proforma Invoice Date", default=fields.Date.context_today,
                                        required=True)
    vendor_id = fields.Many2one('res.partner', string='Supplier', required=True)
    currency_id = fields.Many2one('res.currency', string='Currency', required=True,
                                  default=lambda self: self.env.company.currency_id)

    # Approval workflow
    state = fields.Selection([
        ('draft', 'Draft'),
        ('to_approve', 'To Approve'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    ], string='Status', default='draft', tracking=True)

    approval_date = fields.Datetime(string='Approval Date', readonly=True)
    approved_by = fields.Many2one('res.users', string='Approved By', readonly=True)
    rejection_reason = fields.Text(string='Rejection Reason', readonly=True)

    # Line items
    line_ids = fields.One2many('proforma.invoices.line', 'proforma_id', string="Items")

    # Computed fields
    amount_total = fields.Float(string='Total Amount', compute='_compute_amount_total', store=True)

    # Payment and shipping info
    payment_term = fields.Selection([
        ('cad', 'CAD'),
        ('lc', 'LC'),
        ('tt', 'TT'),
        ('franco', 'FRANCO'),
    ], string='Payment Term', default="lc")

    incoterm = fields.Many2one('account.incoterms', string="Incoterm")
    shipping_method = fields.Selection([
        ('sea', 'Sea Freight'),
        ('air', 'Air Freight'),
        ('land', 'Land Transport'),
    ], string='Shipping Method')

    # Other fields
    terms_conditions = fields.Text(string='Terms and Conditions')
    validity_period = fields.Date(string='Validity Until')
    estimated_delivery_date = fields.Date(string='Estimated Delivery Date')
    shipping_origin = fields.Char(string='Shipping Origin', )
    shipping_destination = fields.Char(string='Shipping Destination', )
    exchange_rate = fields.Float(string='Exchange Rate', default=1.0, readonly=True,
                                 help='Exchange rate applied if supplier currency differs from payment currency')  # Optional
    total_amount = fields.Float(string='Total Price', compute='_compute_total_amount',
                                store=True)  # Maps to total_amount

    country_of_origin = fields.Many2one('res.country', string='Country of Origin', )
    MOD_OF_SHIPMENT_TYPE_SELECTION = [
        ('air', 'AIR'),
        ('sea', 'SEA'),
    ]

    mod_of_shipment = fields.Selection(
        selection=MOD_OF_SHIPMENT_TYPE_SELECTION,
        string="Mod of Shipment ",
        default='air',  # Set a default value if needed
    )
    #port_of_loading = fields.Many2one('purchase.port.loading', string="Port Of Loading")
    port_of_loading = fields.Many2one(
        'purchase.port.loading',
        string="Port Of Loading",
        domain="[('port_type', '=', 'loading')]"
    )
    #port_of_discharge = fields.Many2one('purchase.port.loading', string="Port Of Discharge")
    port_of_discharge = fields.Many2one(
        'purchase.port.loading',
        string="Port Of Discharge",
        domain="[('port_type', '=', 'discharge')]"
    )
    #port_of_final_destination = fields.Many2one('purchase.port.loading', string="Port Of Final Destination")
    port_of_final_destination = fields.Many2one(
        'purchase.port.loading',
        string="Port Of Final Destination",
        domain="[('port_type', '=', 'final_destination')]"
    )
    payment_terms = fields.Float(string="Custom Duty Tax")

    product_id = fields.Many2one('product.product', string='Product')
    description = fields.Text(string='Description')
    quantity = fields.Float(string='Quantity', default=1.0)
    uom_id = fields.Many2one('uom.uom', string='Unit of Measure')
    price_unit = fields.Float(string='Unit Price', digits='Product Price')
    price_subtotal = fields.Float(string='Subtotal', compute='_compute_price_subtotal', store=True)

    @api.depends('line_ids.quantity', 'line_ids.price_unit')
    def _compute_total_amount(self):
        for record in self:
            record.total_amount = sum(line.quantity * line.price_unit for line in record.line_ids)

    # Default methods
    @api.model
    def create(self, vals):
        if vals.get('name', _('New')) == _('New'):
            vals['name'] = self.env['ir.sequence'].next_by_code('proforma.invoices') or _('New')
        return super().create(vals)

    # Computed methods
    @api.depends('line_ids.price_subtotal')
    def _compute_amount_total(self):
        for proforma in self:
            proforma.amount_total = sum(line.price_subtotal for line in proforma.line_ids)

    # Workflow methods
    def action_submit_for_approval(self):
        self.ensure_one()
        if not self.proforma_invoice_no or not self.proforma_invoice_date:
            raise UserError(_("Please fill in Proforma Invoice Number and Date before submitting for approval."))

        self.write({'state': 'to_approve'})
        self._create_approval_activity()
        return True

    def action_submit_proforma_for_approval(self):
        self.ensure_one()
        if not self.proforma_invoice_no or not self.proforma_invoice_date:
            raise UserError(_("Please fill in Proforma Invoice Number and Date before submitting for approval."))

        self.write({
            'proforma_invoice_state': 'to_approve'
        })

        # Schedule activity for approvers
        self.schedule_activity_for_group(
            'custom_purchase_order.group_proforma_invoice_approver',
            summary=f"Proforma Invoice Approval Needed - {self.foreign_reference}",
            note=f"Proforma Invoice {self.proforma_invoice_no} needs your approval."
        )

        return True

    def action_approve(self):
        self.ensure_one()
        if self.state != 'to_approve':
            raise UserError(_("Only Proforma Invoices in 'To Approve' state can be approved."))

        self.write({
            'state': 'approved',
            'approval_date': fields.Datetime.now(),
            'approved_by': self.env.user.id
        })
        return True

    def action_reject(self):
        self.ensure_one()
        if self.state != 'to_approve':
            raise UserError(_("Only Proforma Invoices in 'To Approve' state can be rejected."))

        return {
            'type': 'ir.actions.act_window',
            'name': _('Reject Proforma Invoice'),
            'res_model': 'proforma.invoices.reject.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_proforma_id': self.id}
        }

    def action_print(self):
        return self.env.ref('proforma_invoice.report_proforma_invoice').report_action(self)

    def _create_approval_activity(self):
        self.activity_schedule(
            'mail.mail_activity_data_todo',
            summary=_('Proforma Invoice Approval'),
            note=_('Please review and approve this proforma invoice'),
            user_id=self.env.ref('custom_purchase_order.group_proforma_approver').users[:1].id
        )


class ProformaInvoiceLine(models.Model):
    _name = 'proforma.invoices.line'
    _description = 'Proforma Invoice Line'

    proforma_id = fields.Many2one('proforma.invoices', string='Proforma Invoice', required=True)
    product_id = fields.Many2one('product.product', string='Product')
    description = fields.Text(string='Description')
    quantity = fields.Float(string='Quantity', default=1.0)
    uom_id = fields.Many2one('uom.uom', string='Unit of Measure')
    price_unit = fields.Float(string='Unit Price', digits='Product Price')
    price_subtotal = fields.Float(string='Subtotal', compute='_compute_price_subtotal', store=True)

    @api.depends('quantity', 'price_unit')
    def _compute_price_subtotal(self):
        for line in self:
            line.price_subtotal = line.quantity * line.price_unit

    #@api.onchange('product_id')
    #def _onchange_product_id(self):
     #   if self.product_id:
      #      self.uom_id = self.product_id.uom_id.id
       #     self.price_unit = self.product_id.standard_price
        #    self.description = self.product_id.name

    @api.onchange('product_id')
    def _onchange_product_id(self):
        if self.product_id:
            self.uom_id = self.product_id.uom_id
            self.price_unit = self.product_id.standard_price
            self.description = self.product_id.display_name