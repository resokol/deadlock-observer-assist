function RestartAfterManagerUpdate: Boolean;
begin
  Result := ExpandConstant('{param:DEADLOCKUPDATE|0}') = '1';
end;
