{
  mpm xedit check_errors: xEdit's own Check() on every record of the target plugin, like
  "Check for Errors" in xEdit's menu, but without the window. Changes nothing.
  Writes errors.txt (first line: how many records have errors), then DONE.txt.

  Ported from AgentCreationKit's check_errors.pas (https://github.com/IronAdamant/AgentCreationKit).
  Copyright (c) 2026 IronAdamant. MIT License: the notice is in mpm/win32.py and the full text in
  AgentCreationKit's LICENSE.
  mpm xedit fills in the plugin's name and the run folder below.
}
unit mpmCheckErrors;

const
  TargetFile = '{{TARGET}}';
  OutDir = '{{OUT}}';

var
  report: TStringList;

function CheckElement(indent: Integer; e: IInterface): Boolean;
var
  problem: string;
  i: Integer;
begin
  problem := Check(e);
  Result := problem <> '';
  if Result then
    report.Add(StringOfChar(' ', indent * 2) + Name(e) + ' -> ' + problem);
  for i := ElementCount(e) - 1 downto 0 do
    Result := CheckElement(indent + 1, ElementByIndex(e, i)) or Result;
  if Result and (problem = '') and (indent = 0) then
    report.Add('^^^ in ' + Name(e));
end;

function Initialize: integer;
var
  i, j, bad: integer;
  f: IInterface;
  done: TStringList;
begin
  report := TStringList.Create;
  bad := 0;
  for i := 0 to FileCount - 1 do begin
    f := FileByIndex(i);
    if GetFileName(f) = TargetFile then begin
      for j := 0 to RecordCount(f) - 1 do
        if CheckElement(0, RecordByIndex(f, j)) then
          Inc(bad);
      report.Insert(0, Format('Checked %d records, %d with errors', [RecordCount(f), bad]));
    end;
  end;
  if report.Count = 0 then
    report.Add('Target plugin not loaded');
  report.SaveToFile(OutDir + 'errors.txt');
  report.Free;
  done := TStringList.Create;
  done.Add('ok');
  done.SaveToFile(OutDir + 'DONE.txt');
  done.Free;
  Result := 0;
end;

end.
