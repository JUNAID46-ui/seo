<?php

namespace App\Http\Requests;

use App\Support\CoverArt;
use App\Support\DocumentOptions;
use App\Support\Palette;
use Illuminate\Contracts\Validation\Validator;
use Illuminate\Foundation\Http\FormRequest;
use Illuminate\Http\Exceptions\HttpResponseException;
use Illuminate\Validation\Rule;

class GenerateDocumentRequest extends FormRequest
{
    public function authorize(): bool
    {
        return true;
    }

    public function rules(): array
    {
        $limits = DocumentOptions::catalog()['limits'];
        $isInvoice = $this->input('category') === 'invoice';

        return [
            'category' => ['required', Rule::in(array_keys(DocumentOptions::CATEGORIES))],
            'title' => ['required', 'string', 'max:150'],
            'company_name' => ['nullable', 'string', 'max:150'],
            'company_details' => ['nullable', 'string', 'max:600'],
            'client_name' => ['nullable', 'string', 'max:150'],
            'client_details' => ['nullable', 'string', 'max:600'],
            'subtitle' => ['nullable', 'string', 'max:500'],
            'author' => ['nullable', 'string', 'max:150'],
            'document_date' => ['nullable', 'date'],
            'reference' => ['nullable', 'string', 'max:60'],
            'footer_note' => ['nullable', 'string', 'max:120'],
            'template_id' => ['required', Rule::in(array_keys(DocumentOptions::TEMPLATES))],
            'accent' => ['required', 'regex:/^#[0-9A-Fa-f]{6}$/'],
            'secondary' => ['nullable', 'regex:/^#[0-9A-Fa-f]{6}$/'],
            'cover_style' => ['nullable', Rule::in(CoverArt::ids())],
            'chart_palette' => ['nullable', Rule::in(Palette::chartPaletteNames())],
            'typography' => ['required', Rule::in(array_keys(DocumentOptions::TYPOGRAPHY))],
            'orientation' => ['required', Rule::in(DocumentOptions::ORIENTATIONS)],
            'paper' => ['required', Rule::in(array_keys(DocumentOptions::PAPER))],
            'status' => ['nullable', Rule::in(DocumentOptions::STATUSES)],
            'include_cover' => ['required', 'boolean'],
            'include_toc' => ['required', 'boolean'],
            'page_numbers' => ['required', 'boolean'],
            'include_signoff' => ['nullable', 'boolean'],
            'preview' => ['nullable', 'boolean'],

            'sections' => [$isInvoice ? 'nullable' : 'required', 'array', 'max:'.$limits['sections']],
            'sections.*.heading' => ['required', 'string', 'max:180'],
            'sections.*.body' => ['nullable', 'string', 'max:'.$limits['section_body']],

            'invoice' => [$isInvoice ? 'required' : 'nullable', 'array'],
            'invoice.number' => ['nullable', 'string', 'max:40'],
            'invoice.due_date' => ['nullable', 'date'],
            'invoice.currency' => ['nullable', Rule::in(array_keys(DocumentOptions::CURRENCIES))],
            'invoice.tax_label' => ['nullable', 'string', 'max:30'],
            'invoice.tax_rate' => ['nullable', 'numeric', 'min:0', 'max:100'],
            'invoice.discount' => ['nullable', 'numeric', 'min:0', 'max:1000000000'],
            'invoice.amount_paid' => ['nullable', 'numeric', 'min:0', 'max:1000000000'],
            'invoice.payment_details' => ['nullable', 'string', 'max:1000'],
            'invoice.notes' => ['nullable', 'string', 'max:2000'],
            'invoice.items' => [$isInvoice ? 'required' : 'nullable', 'array', 'min:1', 'max:'.$limits['invoice_items']],
            'invoice.items.*.description' => ['required', 'string', 'max:200'],
            'invoice.items.*.details' => ['nullable', 'string', 'max:400'],
            'invoice.items.*.quantity' => ['required', 'numeric', 'min:0', 'max:1000000'],
            'invoice.items.*.unit_price' => ['required', 'numeric', 'min:0', 'max:1000000000'],

            'logo' => ['nullable', 'file', 'image', 'mimes:png,jpg,jpeg', 'max:'.$limits['logo_kb'], 'dimensions:max_width=4000,max_height=4000'],
        ];
    }

    public function messages(): array
    {
        return [
            'sections.required' => 'Add at least one section to the document.',
            'sections.*.heading.required' => 'Every section needs a heading.',
            'invoice.items.required' => 'Add at least one line item to the invoice.',
            'invoice.items.*.description.required' => 'Every invoice line needs a description.',
            'accent.regex' => 'The accent colour must be a hex value such as #4568F5.',
            'secondary.regex' => 'The secondary colour must be a hex value such as #F5A524.',
        ];
    }

    protected function failedValidation(Validator $validator)
    {
        throw new HttpResponseException(response()->json([
            'message' => 'Please check the document details and try again.',
            'errors' => $validator->errors(),
        ], 422));
    }
}
