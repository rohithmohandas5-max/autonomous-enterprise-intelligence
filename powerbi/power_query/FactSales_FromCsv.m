// CSV alternative (after: python scripts/export_powerbi.py). Set ExportFolder to the absolute path of powerbi/exports.
let
    Source = Csv.Document(File.Contents(ExportFolder & "\fact_sales.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Promoted, {
        {"order_date", type date}, {"quantity", Int64.Type}, {"gross_sales", type number}, {"discount_amount", type number},
        {"net_sales", type number}, {"cogs", type number}, {"gross_profit", type number}, {"returned_quantity", Int64.Type},
        {"refund_amount", type number}, {"net_revenue", type number}, {"is_revenue_order", type logical}})
in
    Typed
