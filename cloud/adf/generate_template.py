"""Generate the ADF ARM template; checked-in template.json should match output."""
import json
from pathlib import Path

TABLES = [
    ("customers","dim_customer",[("customer_id","Int32"),("name","String"),("region","String"),("created_date","DateTime")]),
    ("products","dim_product",[("product_id","Int32"),("sku","String"),("category","String"),("list_price_cents","Int64")]),
    ("orders","dim_order",[("order_id","Int64"),("customer_id","Int32"),("order_date","DateTime"),("status","String")]),
    ("order_lines","fact_order_line",[("order_id","Int64"),("line_number","Int32"),("product_id","Int32"),("quantity","Int32"),("unit_price_cents","Int64")])
]
API="2018-06-01"
def expr(v): return {"value":v,"type":"Expression"}
def param(name): return {"type":"String"}
def ls(name): return {"referenceName":name,"type":"LinkedServiceReference"}
def dataset(name,params): return {"referenceName":name,"type":"DatasetReference","parameters":params}
def resource(kind,name,properties,depends=()):
    return {"type":f"Microsoft.DataFactory/factories/{kind}","apiVersion":API,
            "name":f"[concat(parameters('factoryName'), '/{name}')]","properties":properties,
            "dependsOn":[f"[resourceId('Microsoft.DataFactory/factories/{k}', parameters('factoryName'), '{n}')]" for k,n in depends]}

resources=[]
resources.append(resource("linkedservices","SqlServerOnPrem",{
    "type":"SqlServer","typeProperties":{"server":"[parameters('sqlServerHost')]","database":"[parameters('sqlServerDatabase')]",
        "authenticationType":"SQL","userName":"[parameters('sqlServerUser')]","encrypt":"mandatory","trustServerCertificate":False,
        "password":{"type":"SecureString","value":"[parameters('sqlServerPassword')]"}},
    "connectVia":{"referenceName":"[parameters('selfHostedIntegrationRuntime')]","type":"IntegrationRuntimeReference"}
}))
resources.append(resource("linkedservices","LakeStorage",{
    "type":"AzureBlobFS","typeProperties":{"url":"[parameters('storageDfsUrl')]"}
}))
resources.append(resource("linkedservices","SynapseWarehouse",{
    "type":"AzureSqlDW","typeProperties":{"server":"[parameters('synapseHost')]","database":"[parameters('synapseDatabase')]",
        "authenticationType":"SQL","userName":"[parameters('synapseUser')]","encrypt":"mandatory","trustServerCertificate":False,
        "password":{"type":"SecureString","value":"[parameters('synapsePassword')]"}}
}))
resources.append(resource("datasets","SqlTable",{
    "linkedServiceName":ls("SqlServerOnPrem"),"parameters":{"table":param("table")},
    "type":"SqlServerTable","schema":[],
    "typeProperties":{"schema":"dbo","table":expr("@dataset().table")}
},[("linkedservices","SqlServerOnPrem")]))
resources.append(resource("datasets","LakeCsv",{
    "linkedServiceName":ls("LakeStorage"),"parameters":{"folder":param("folder"),"file":param("file")},
    "type":"DelimitedText","schema":[],
    "typeProperties":{"location":{"type":"AzureBlobFSLocation","fileSystem":"[parameters('fileSystem')]",
                                  "folderPath":expr("@dataset().folder"),"fileName":expr("@dataset().file")},
                       "columnDelimiter":",","rowDelimiter":"\n","escapeChar":'"',"quoteChar":'"',"firstRowAsHeader":True,
                       "encodingName":"utf-8"}
},[("linkedservices","LakeStorage")]))
resources.append(resource("datasets","SynapseTable",{
    "linkedServiceName":ls("SynapseWarehouse"),"parameters":{"table":param("table")},
    "type":"AzureSqlDWTable","schema":[],
    "typeProperties":{"schema":"dbo","table":expr("@dataset().table")}
},[("linkedservices","SynapseWarehouse")]))
def foreach_pipeline(name,copy,items,dependencies):
    return resource("pipelines",name,{"parameters":{"runId":param("runId")},
        "activities":[{"name":"EachTable","type":"ForEach","dependsOn":[],"userProperties":[],
                       "typeProperties":{"isSequential":True,"items":items,"activities":[copy]}}]},
                       [("datasets",ds) for ds in dependencies])

raw_items=[]
load_items=[]
for source,target,columns in TABLES:
    raw_names=[{"list_price_cents":"list_price","unit_price_cents":"unit_price"}.get(c,c) for c,_ in columns]
    raw_items.append({"source":source,"mappings":[{"source":{"name":n},"sink":{"name":n}} for n in raw_names]})
    load_items.append({"source":source,"target":target,
                       "mappings":[{"source":{"name":c,"type":"String"},"sink":{"name":c,"type":t}} for c,t in columns]})

# ADF ForEach items accepts an array expression. The list of known tables/maps is
# stored as JSON in pipeline defaultValue by a second pipeline parameter.
def pipeline_with_items(name,copy,items,dependencies):
    r=foreach_pipeline(name,copy,expr("@pipeline().parameters.tableMaps"),dependencies)
    r["properties"]["parameters"]["tableMaps"]={"type":"Array","defaultValue":items}
    return r

raw_copy={"name":"ExportTable","type":"Copy","dependsOn":[],
          "policy":{"timeout":"0.01:00:00","retry":1,"retryIntervalInSeconds":30,"secureOutput":False,"secureInput":False},
          "inputs":[dataset("SqlTable",{"table":expr("@item().source")})],
          "outputs":[dataset("LakeCsv",{"folder":expr("@concat('raw/', pipeline().parameters.runId)"),"file":expr("@concat(item().source, '.csv')")})],
          "typeProperties":{"source":{"type":"SqlServerSource","queryTimeout":"02:00:00","partitionOption":"None"},
                            "sink":{"type":"DelimitedTextSink","storeSettings":{"type":"AzureBlobFSWriteSettings"},
                                    "formatSettings":{"type":"DelimitedTextWriteSettings","quoteAllText":True,"fileExtension":".csv"}},
                            "enableStaging":False,
                            "translator":{"type":"TabularTranslator","mappings":expr("@item().mappings")}}}
load_copy={"name":"LoadCleanTable","type":"Copy","dependsOn":[],
           # No auto-retry: a partial insert could create duplicate rows.
           "policy":{"timeout":"0.01:00:00","retry":0,"retryIntervalInSeconds":30,"secureOutput":False,"secureInput":False},
           "inputs":[dataset("LakeCsv",{"folder":expr("@concat('clean/', pipeline().parameters.runId)"),
                                        "file":expr("@concat(item().source,'.csv')")})],
           "outputs":[dataset("SynapseTable",{"table":expr("@item().target")})],
           "typeProperties":{"source":{"type":"DelimitedTextSource","storeSettings":{"type":"AzureBlobFSReadSettings","recursive":False},
                                       "formatSettings":{"type":"DelimitedTextReadSettings"}},
                             "sink":{"type":"SqlDWSink","allowCopyCommand":True,"copyCommandSettings":{"additionalOptions":{"DATEFORMAT":"'ymd'","MAXERRORS":"0"}}},
                             "enableStaging":False,
                             "translator":{"type":"TabularTranslator","mappings":expr("@item().mappings"),
                                           "typeConversion":True,"typeConversionSettings":{"allowDataTruncation":False,
                                                                                            "treatBooleanAsNumber":False,
                                                                                            "dateTimeFormat":"yyyy-MM-dd"}}}}
resources += [
    pipeline_with_items("ExportSqlServerToRaw",raw_copy,raw_items,["SqlTable","LakeCsv"]),
    pipeline_with_items("LoadCleanToSynapse",load_copy,load_items,["LakeCsv","SynapseTable"]),
]
template={
    "$schema":"https://schema.management.azure.com/schemas/2019-04-01/deploymentTemplate.json#",
    "contentVersion":"1.0.0.0",
    "parameters":{
        "factoryName":{"type":"string","metadata":{"description":"Existing Data Factory name"}},
        "selfHostedIntegrationRuntime":{"type":"string","metadata":{"description":"Existing online self-hosted IR name"}},
        "sqlServerHost":{"type":"string"},
        "sqlServerDatabase":{"type":"string"},
        "sqlServerUser":{"type":"string"},
        "sqlServerPassword":{"type":"secureString"},
        "storageDfsUrl":{"type":"string","metadata":{"description":"https://ACCOUNT.dfs.core.windows.net"}},
        "fileSystem":{"type":"string","defaultValue":"migration"},
        "synapseHost":{"type":"string"},
        "synapseDatabase":{"type":"string"},
        "synapseUser":{"type":"string"},
        "synapsePassword":{"type":"secureString"}
    },"resources":resources
}
if __name__=="__main__":
    Path(__file__).with_name("template.json").write_text(json.dumps(template,indent=2)+"\n")
