var
  DatabasePage: TInputDirWizardPage;
  DatabaseOriginal: String;

function DatabaseRegistryKey: String;
begin
  Result := 'Software\DeadlockManagers\{#DatabaseProduct}';
end;

procedure InitializeWizard;
begin
  DatabaseOriginal := ExpandConstant('{#DatabaseDefault}');
  if not RegQueryStringValue(HKCU, DatabaseRegistryKey, 'DatabaseDirectory', DatabaseOriginal) then
    DatabaseOriginal := ExpandConstant('{#DatabaseDefault}');
  DatabasePage := CreateInputDirPage(wpSelectDir, CustomMessage('DatabaseTitle'),
    CustomMessage('DatabaseSubtitle'), CustomMessage('DatabaseDescription'), False, '');
  DatabasePage.Add(CustomMessage('DatabaseFolder'));
  DatabasePage.Values[0] := DatabaseOriginal;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = DatabasePage.ID) and WizardSilent;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  { Interactive installations may request a migration; silent auto-updates
    never change the previously selected path. The app copies on restart. }
  if (CurStep = ssPostInstall) and (not WizardSilent) then begin
    if CompareText(DatabasePage.Values[0], DatabaseOriginal) <> 0 then
      RegWriteStringValue(HKCU, DatabaseRegistryKey, 'PendingDatabaseDirectory', DatabasePage.Values[0]);
  end;
end;
